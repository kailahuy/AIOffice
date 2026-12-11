import { CommonModule } from '@angular/common';
import {
  AfterViewInit, Component, ElementRef, EventEmitter, Input,
  OnChanges, OnDestroy, Output, SimpleChanges, ViewChild
} from '@angular/core';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Agent, AgentEvent, CompanyAssignment, Department } from './api.service';
import { AvcoLanguage, TRANSLATIONS, translateAgentName } from './i18n';

interface AgentMotion {
  waypoints: THREE.Vector3[];
  segmentIndex: number;
  state: 'DIRECTING' | 'MEETING' | 'RETURNING';
  finalRotation: number;
  finalOfficeState?: string;
  speed: number;
}

@Component({
  selector: 'avco-office-scene',
  standalone: true,
  imports: [CommonModule],
  template: `
    <div #viewport class="viewport"></div>
    <div class="scene-tools">
      <button type="button" (click)="fitView()">⌗ {{ t('allAgents') }}</button>
      <button type="button" (click)="topView()">{{ t('topView') }}</button>
      <button type="button" (click)="toggleAgentNames()">{{ showAllAgentNames ? t('hideNames') : t('showNames') }}</button>
      <button type="button" (click)="zoomOut()">−</button>
      <button type="button" (click)="zoomIn()">+</button>
    </div>
    <div class="scene-guide">{{ t('sceneGuide') }}</div>
    <div class="scene-error" *ngIf="error">{{ error }}</div>
  `,
  styles: [
    ':host{display:block;position:relative;width:100%;height:100%;min-height:520px;isolation:isolate}',
    '.viewport{position:absolute;inset:0;overflow:hidden}',
    '.viewport canvas{display:block;width:100%;height:100%;outline:none}',
    '.scene-tools{position:absolute;left:14px;top:58px;display:flex;flex-wrap:wrap;gap:6px;z-index:3;max-width:calc(100% - 28px)}',
    '.scene-guide{position:absolute;left:14px;bottom:12px;z-index:3;padding:7px 9px;border:1px solid rgba(67,100,128,.65);border-radius:7px;background:rgba(8,20,33,.82);color:#9ab2c8;font:600 8px Inter,Arial,sans-serif;letter-spacing:.2px;pointer-events:none;backdrop-filter:blur(8px)}',
    '.scene-tools button{padding:7px 10px;border:1px solid #36536d;border-radius:7px;background:rgba(9,23,38,.88);color:#c9e0f3;font:700 8px Inter,Arial,sans-serif;letter-spacing:.7px;cursor:pointer;backdrop-filter:blur(8px)}',
    '.scene-tools button:hover{border-color:#75bfff;background:#15324c;color:#fff}',
    '.scene-error{position:absolute;left:14px;right:14px;bottom:14px;padding:10px;border-radius:8px;background:#392b20;color:#ffd6a8;font-size:11px}'
  ]
})
export class OfficeSceneComponent implements AfterViewInit, OnChanges, OnDestroy {
  @Input() agents: Agent[] = [];
  @Input() departments: Department[] = [];
  @Input() statuses: Record<string, string> = {};
  @Input() events: AgentEvent[] = [];
  @Input() activeAssignments: CompanyAssignment[] = [];
  @Input() language: AvcoLanguage = 'vi';
  @Input() selectedAgentCode = '';
  @Input() focusRequest = 0;
  @Input() fitRequest = 0;
  @Output() agentSelected = new EventEmitter<Agent>();
  @ViewChild('viewport', { static: true }) viewport!: ElementRef<HTMLDivElement>;

  error = '';
  showAllAgentNames = false;

  private scene?: THREE.Scene;
  private camera?: THREE.OrthographicCamera;
  private renderer?: THREE.WebGLRenderer;
  private controls?: OrbitControls;
  private world?: THREE.Group;
  private observer?: ResizeObserver;
  private frame = 0;
  private hasAutoFitted = false;
  private isWideView = true;
  private lastLabelZoom = -1;
  private activeAssignmentSignature = '';
  private agentStructureKey = '';
  private departmentStructureKey = '';
  private lastProcessedOfficeEventId = 0;
  private initializedOfficeEventCursor = false;
  private animationElapsed = 0;
  private readonly animationClock = new THREE.Clock();
  private readonly agentRoots: THREE.Group[] = [];
  private readonly raycaster = new THREE.Raycaster();
  private readonly pointer = new THREE.Vector2();

  private readonly palette = [
    0x5b9df5, // Executive
    0x32b7a2, // Research
    0x9a7be8, // Marketing
    0xe6a24d, // Creative
    0xe56f91, // Production
    0x65b978  // Quality
  ];

  private readonly roomWidth = 10.8;
  private readonly roomDepth = 8.8;
  private readonly gapX = 1.1;
  private readonly gapZ = 1.6;
  private readonly meetingRoomWidth = 10.8;
  private readonly meetingRoomDepth = 6.8;
  private get meetingRoomCenterZ(): number {
    return this.roomDepth + this.gapZ / 2 + this.meetingRoomDepth / 2 + 1.1;
  }
  private get buildingMinZ(): number {
    return -(this.roomDepth + this.gapZ / 2 + 0.6);
  }
  private get buildingMaxZ(): number {
    return this.meetingRoomCenterZ + this.meetingRoomDepth / 2 + 0.6;
  }
  private get buildingDepth(): number { return this.buildingMaxZ - this.buildingMinZ; }
  private get buildingCenterZ(): number { return (this.buildingMinZ + this.buildingMaxZ) / 2; }

  t(key: string): string {
    return TRANSLATIONS[this.language]?.[key] || TRANSLATIONS.vi[key] || key;
  }

  private departmentLabel(code: string): string {
    const keys: Record<string,string> = {executive:'deptExecutive',research:'deptResearch',creative:'deptCreative',marketing:'deptMarketing',production:'deptProduction',quality:'deptQuality'};
    return keys[code] ? this.t(keys[code]) : code;
  }

  private agentLabel(name: string): string {
    return translateAgentName(name,this.language);
  }

  ngAfterViewInit(): void {
    this.initialize();
    this.rebuildOffice();
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (this.renderer && (changes['agents'] || changes['departments'] || changes['language'])) {
      const nextAgentKey = this.getAgentStructureKey();
      const nextDepartmentKey = this.getDepartmentStructureKey();
      const structureChanged =
        nextAgentKey !== this.agentStructureKey ||
        nextDepartmentKey !== this.departmentStructureKey || !!changes['language'];

      if (structureChanged) {
        this.rebuildOffice();
      }
    }

    // Polling updates Agent indicators in-place; never rebuild geometry for status-only changes.
    if (this.renderer && changes['statuses']) {
      this.updateAgentStatuses();
    }

    if (this.renderer && changes['selectedAgentCode']) {
      this.updateSelectedAgentMarker();
    }
    if (this.renderer && changes['events']) {
      this.applyOfficeEvents();
    }
    if (this.renderer && changes['activeAssignments']) {
      this.updateAgentActivityMarkers();
    }
    if (this.renderer && changes['focusRequest'] && this.selectedAgentCode) {
      requestAnimationFrame(() => this.focusAgent(this.selectedAgentCode));
    }
    if (this.renderer && changes['fitRequest'] && this.fitRequest > 0) {
      requestAnimationFrame(() => this.fitView());
    }
  }

  ngOnDestroy(): void {
    cancelAnimationFrame(this.frame);
    this.observer?.disconnect();
    this.controls?.removeEventListener('start', this.onControlsStart);
    this.controls?.dispose();

    if (this.world) {
      this.scene?.remove(this.world);
      this.disposeObject(this.world);
    }

    this.renderer?.dispose();
    this.renderer?.domElement.removeEventListener('contextmenu', this.preventContextMenu);
    this.renderer?.domElement.remove();
  }

  fitView(): void {
    if (!this.camera || !this.controls) return;

    const totalWidth = 3 * this.roomWidth + 2 * this.gapX + 1.2;
    const center = new THREE.Vector3(0, 1.35, this.buildingCenterZ);
    const direction = new THREE.Vector3(1.05, 1.32, 1.25).normalize();
    const forward = direction.clone().negate();
    const right = new THREE.Vector3().crossVectors(forward, new THREE.Vector3(0, 1, 0)).normalize();
    const viewUp = new THREE.Vector3().crossVectors(right, forward).normalize();

    // Fit the actual projected building bounds instead of its oversized enclosing sphere.
    const halfWidth = totalWidth / 2 + 1.7;
    const minY = -0.65;
    const maxY = 3.2;
    const minZ = this.buildingMinZ - 1.7;
    const maxZ = this.buildingMaxZ + 1.7;
    let minRight = Infinity, maxRight = -Infinity;
    let minUp = Infinity, maxUp = -Infinity;

    for (const x of [-halfWidth, halfWidth]) {
      for (const y of [minY, maxY]) {
        for (const z of [minZ, maxZ]) {
          const offset = new THREE.Vector3(x, y, z).sub(center);
          const projectedRight = offset.dot(right);
          const projectedUp = offset.dot(viewUp);
          minRight = Math.min(minRight, projectedRight);
          maxRight = Math.max(maxRight, projectedRight);
          minUp = Math.min(minUp, projectedUp);
          maxUp = Math.max(maxUp, projectedUp);
        }
      }
    }

    const host = this.viewport.nativeElement;
    const aspect = Math.max(host.clientWidth / Math.max(host.clientHeight, 1), 0.35);
    const requiredWidth = (maxRight - minRight) * 1.12;
    const requiredHeight = (maxUp - minUp) * 1.12;
    const viewHeight = Math.max(requiredHeight, requiredWidth / aspect);
    const viewWidth = viewHeight * aspect;
    const target = center
      .addScaledVector(right, (minRight + maxRight) / 2)
      .addScaledVector(viewUp, (minUp + maxUp) / 2);

    this.camera.left = -viewWidth / 2;
    this.camera.right = viewWidth / 2;
    this.camera.top = viewHeight / 2;
    this.camera.bottom = -viewHeight / 2;
    this.camera.zoom = 1;
    this.camera.near = 0.1;
    this.camera.far = 300;
    this.camera.up.set(0, 1, 0);
    this.camera.position.copy(target).addScaledVector(direction, 85);
    this.camera.lookAt(target);
    this.camera.updateProjectionMatrix();

    this.controls.target.copy(target);
    this.controls.minDistance = 18;
    this.controls.maxDistance = 180;
    this.controls.minZoom = 0.45;
    this.controls.maxZoom = 8;
    this.controls.update();

    this.hasAutoFitted = true;
    this.isWideView = true;
  }

  zoomIn(): void {
    if (!this.camera) return;
    this.camera.zoom = Math.min(this.camera.zoom * 1.25, 8);
    this.camera.updateProjectionMatrix();
    this.isWideView = false;
  }

  zoomOut(): void {
    if (!this.camera) return;
    this.camera.zoom = Math.max(this.camera.zoom / 1.25, 0.45);
    this.camera.updateProjectionMatrix();
    this.isWideView = false;
  }

  topView(): void {
    if (!this.camera || !this.controls) return;

    const totalWidth = 3 * this.roomWidth + 2 * this.gapX + 7.2;
    const totalDepth = this.buildingDepth + 3.2;
    const host = this.viewport.nativeElement;
    const aspect = Math.max(host.clientWidth / Math.max(host.clientHeight, 1), 0.25);
    const viewHeight = Math.max(totalDepth, totalWidth / aspect) * 1.14;
    const viewWidth = viewHeight * aspect;
    const target = new THREE.Vector3(0, 0.85, this.buildingCenterZ);

    this.camera.left = -viewWidth / 2;
    this.camera.right = viewWidth / 2;
    this.camera.top = viewHeight / 2;
    this.camera.bottom = -viewHeight / 2;
    this.camera.zoom = 1;
    this.camera.up.set(0, 0, -1);
    this.camera.position.set(target.x + 0.01, target.y + 85, target.z + 0.01);
    this.camera.updateProjectionMatrix();

    this.controls.target.copy(target);
    this.controls.update();
    this.isWideView = false;
  }

  private initialize(): void {
    try {
      const host = this.viewport.nativeElement;

      this.scene = new THREE.Scene();
      this.scene.background = new THREE.Color(0x091522);

      this.camera = new THREE.OrthographicCamera(-24, 24, 24, -24, 0.1, 260);
      this.camera.position.set(34, 38, 43);
      this.camera.lookAt(0, 0, 0);

      this.renderer = new THREE.WebGLRenderer({
        antialias: true,
        powerPreference: 'high-performance'
      });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
      this.renderer.shadowMap.enabled = true;
      this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
      this.renderer.toneMappingExposure = 1.12;
      host.appendChild(this.renderer.domElement);

      this.controls = new OrbitControls(this.camera, this.renderer.domElement);
      this.controls.enableDamping = true;
      this.controls.dampingFactor = 0.075;
      this.controls.enablePan = true;
      this.controls.screenSpacePanning = true;
      this.controls.minZoom = 0.45;
      this.controls.maxZoom = 8;

      // Map-like navigation: left drag pans the whole office, right drag rotates.
      this.controls.mouseButtons = {
        LEFT: THREE.MOUSE.PAN,
        MIDDLE: THREE.MOUSE.DOLLY,
        RIGHT: THREE.MOUSE.ROTATE
      };
      this.controls.panSpeed = 1.15;
      this.controls.rotateSpeed = 0.72;
      this.controls.zoomSpeed = 1.0;

      this.controls.minDistance = 22;
      this.controls.maxDistance = 130;
      this.controls.addEventListener('start', this.onControlsStart);
      this.controls.minPolarAngle = 0.16;
      this.controls.maxPolarAngle = Math.PI * 0.47;
      this.controls.target.set(0, 0.4, 0);

      this.scene.add(new THREE.HemisphereLight(0xe1efff, 0x6a6258, 2.0));

      const keyLight = new THREE.DirectionalLight(0xfff0dc, 3.0);
      keyLight.position.set(-20, 38, 24);
      keyLight.castShadow = true;
      keyLight.shadow.mapSize.set(2048, 2048);
      keyLight.shadow.camera.left = -32;
      keyLight.shadow.camera.right = 32;
      keyLight.shadow.camera.top = 28;
      keyLight.shadow.camera.bottom = -28;
      keyLight.shadow.bias = -0.00025;
      this.scene.add(keyLight);

      const fillLight = new THREE.DirectionalLight(0x9bcfff, 1.0);
      fillLight.position.set(28, 20, -24);
      this.scene.add(fillLight);

      const ambientAccent = new THREE.PointLight(0x3d88c9, 18, 48);
      ambientAccent.position.set(0, 9, 0);
      this.scene.add(ambientAccent);

      this.observer = new ResizeObserver(() => this.resize());
      this.observer.observe(host);
      this.resize();

      this.renderer.domElement.style.touchAction = 'none';
      this.renderer.domElement.addEventListener('contextmenu', this.preventContextMenu);
      this.renderer.domElement.addEventListener('click', this.onCanvasClick);
      this.renderer.domElement.addEventListener('pointermove', this.onCanvasPointerMove);

      const animate = (): void => {
        this.frame = requestAnimationFrame(animate);
        this.controls?.update();
        this.updateAgentAnimations(Math.min(this.animationClock.getDelta(), 0.05));
        if (this.renderer && this.scene && this.camera) {
          if (Math.abs(this.camera.zoom - this.lastLabelZoom) > 0.04) {
            this.lastLabelZoom = this.camera.zoom;
            this.updateAgentLabelVisibility('');
          }
          this.renderer.render(this.scene, this.camera);
        }
      };
      animate();
    } catch (cause) {
      this.error = 'Không thể khởi tạo WebGL. Hãy bật Hardware Acceleration trong trình duyệt.';
      console.error('AVCO 3D office initialization failed', cause);
    }
  }

  private readonly onCanvasClick = (event: MouseEvent): void => this.pickAgent(event);
  private readonly preventContextMenu = (event: MouseEvent): void => event.preventDefault();
  private readonly onControlsStart = (): void => { this.isWideView = false; };

  private readonly onCanvasPointerMove = (event: PointerEvent): void => {
    if (!this.renderer || !this.camera) return;

    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    this.pointer.set(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1
    );

    this.raycaster.setFromCamera(this.pointer, this.camera);
    const hit = this.raycaster.intersectObjects(this.agentRoots, true)[0];
    let hoveredRoot: THREE.Object3D | null = hit?.object || null;
    while (hoveredRoot && !hoveredRoot.userData['agent']) {
      hoveredRoot = hoveredRoot.parent;
    }

    const hoveredAgent = hoveredRoot?.userData['agent'] as Agent | undefined;
    this.renderer.domElement.style.cursor = hoveredAgent ? 'pointer' : 'grab';
    this.updateAgentLabelVisibility(hoveredAgent?.code || '');
  };

  private rebuildOffice(): void {
    if (!this.scene || !this.renderer) return;

    const cameraSnapshot = this.hasAutoFitted && this.camera && this.controls ? {
      position: this.camera.position.clone(),
      up: this.camera.up.clone(),
      zoom: this.camera.zoom,
      left: this.camera.left,
      right: this.camera.right,
      top: this.camera.top,
      bottom: this.camera.bottom,
      target: this.controls.target.clone(),
      isWideView: this.isWideView
    } : null;

    if (this.world) {
      this.scene.remove(this.world);
      this.disposeObject(this.world);
    }

    this.world = new THREE.Group();
    this.agentRoots.length = 0;
    this.activeAssignmentSignature = '';

    const departments = this.departments.length ? this.departments : [
      { code: 'executive', name: 'Điều hành', agent_count: 8 },
      { code: 'research', name: 'Nghiên cứu', agent_count: 8 },
      { code: 'marketing', name: 'Marketing', agent_count: 8 },
      { code: 'creative', name: 'Sáng tạo', agent_count: 8 },
      { code: 'production', name: 'Sản xuất', agent_count: 8 },
      { code: 'quality', name: 'Kiểm duyệt', agent_count: 8 }
    ];

    this.addBuildingBase();

    departments.forEach((department, departmentIndex) => {
      const column = departmentIndex % 3;
      const row = Math.floor(departmentIndex / 3);
      const centerX = (column - 1) * (this.roomWidth + this.gapX);
      const centerZ = (row === 0 ? -1 : 1) * (this.roomDepth + this.gapZ) / 2;
      const color = this.palette[departmentIndex % this.palette.length];

      this.addDepartmentRoom(
        department,
        departmentIndex,
        centerX,
        centerZ,
        color,
        row === 0
      );

      const members = this.agents.filter(agent => agent.department === department.code);
      const visibleMembers: Agent[] = members.length
        ? members.slice(0, 8)
        : Array.from({ length: Math.min(department.agent_count || 8, 8) }, (_, index) => ({
            code: department.code + '_' + String(index + 1).padStart(2, '0'),
            name: department.name + ' ' + String(index + 1).padStart(2, '0'),
            department: department.code,
            role: 'AI Agent',
            skills: []
          }));

      visibleMembers.forEach((agent, agentIndex) => {
        const columnIndex = agentIndex % 4;
        const rowIndex = Math.floor(agentIndex / 4);
        const localX = (columnIndex - 1.5) * 2.18;
        const localZ = rowIndex === 0 ? -1.55 : 1.55;

        const doorSign = row === 0 ? 1 : -1;
        const doorPosition = new THREE.Vector3(
          centerX,
          0.23,
          centerZ + doorSign * (this.roomDepth / 2 + 0.9)
        );
        const stagingPosition = new THREE.Vector3(
          centerX,
          0.23,
          centerZ + doorSign * (this.roomDepth / 2 - 0.9)
        );
        this.addWorkstation(
          agent,
          centerX + localX,
          centerZ + localZ,
          color,
          rowIndex === 0 ? Math.PI : 0,
          doorPosition,
          stagingPosition
        );
      });
    });

    this.addMeetingRoom();
    this.addCentralHub();
    this.addCorridorPlants();

    this.scene.add(this.world);
    this.agentStructureKey = this.getAgentStructureKey();
    this.departmentStructureKey = this.getDepartmentStructureKey();
    this.updateSelectedAgentMarker();
    this.updateAgentStatuses();
    this.updateAgentActivityMarkers();
    this.applyOfficeEvents();

    if (cameraSnapshot) {
      requestAnimationFrame(() => this.restoreCameraState(cameraSnapshot));
    } else {
      requestAnimationFrame(() => this.fitView());
    }
  }

  private getAgentStructureKey(): string {
    return JSON.stringify(this.agents.map(agent => [
      agent.code, agent.name, agent.department, agent.role
    ]));
  }

  private getDepartmentStructureKey(): string {
    return JSON.stringify(this.departments.map(department => [
      department.code, department.name, department.agent_count
    ]));
  }

  private restoreCameraState(snapshot: {
    position: THREE.Vector3;
    up: THREE.Vector3;
    zoom: number;
    left: number;
    right: number;
    top: number;
    bottom: number;
    target: THREE.Vector3;
    isWideView: boolean;
  }): void {
    if (!this.camera || !this.controls) return;

    this.camera.position.copy(snapshot.position);
    this.camera.up.copy(snapshot.up);
    this.camera.zoom = snapshot.zoom;
    this.camera.left = snapshot.left;
    this.camera.right = snapshot.right;
    this.camera.top = snapshot.top;
    this.camera.bottom = snapshot.bottom;
    this.camera.updateProjectionMatrix();
    this.controls.target.copy(snapshot.target);
    this.controls.update();
    this.isWideView = snapshot.isWideView;
  }

  private updateAgentActivityMarkers(): void {
    if (!this.agentRoots.length) return;
    const active = this.activeAssignments.filter(row => row.status === 'RUNNING' || row.status === 'MEETING');
    const visibleMarkerCodes = new Set(active.slice(0, 6).map(row => row.agent_code));
    const signature = active.map(row => [row.agent_code, row.project_id, row.task_id, row.task_title, row.action, row.status].join('|')).sort().join('||');
    if (signature === this.activeAssignmentSignature) return;
    this.activeAssignmentSignature = signature;

    const byAgent = new Map<string, CompanyAssignment>();
    for (const assignment of active) {
      if (!byAgent.has(assignment.agent_code)) byAgent.set(assignment.agent_code, assignment);
    }
    for (const root of this.agentRoots) {
      const agent = root.userData['agent'] as Agent | undefined;
      if (!agent) continue;
      const oldMarker = root.userData['activityMarker'] as THREE.Sprite | undefined;
      if (oldMarker) {
        root.remove(oldMarker);
        this.disposeObject(oldMarker);
      }
      const assignment = byAgent.get(agent.code);
      const halo = root.userData['activityHalo'] as THREE.Mesh | undefined;
      if (!assignment) {
        root.userData['activityMarker'] = null;
        if (halo) halo.visible = false;
        continue;
      }
      const accent = assignment.status === 'MEETING' ? 0x9a7be8 : 0x39d99b;
      if (halo) {
        const haloMaterial = halo.material as THREE.MeshBasicMaterial;
        haloMaterial.color.setHex(accent);
        haloMaterial.opacity = assignment.status === 'MEETING' ? 0.58 : 0.76;
        halo.visible = true;
      }
      if (!visibleMarkerCodes.has(agent.code)) {
        root.userData['activityMarker'] = null;
        continue;
      }
      const marker = this.makeActivityPill(
        this.truncate(assignment.action || assignment.task_title, 22),
        'PROJECT #' + assignment.project_id,
        accent,
      );
      marker.position.set(0, 2.62, 0.72);
      marker.scale.set(2.35, 0.48, 1);
      marker.visible = true;
      root.userData['activityMarker'] = marker;
      root.add(marker);
    }
  }

  private updateAgentStatuses(): void {
    for (const root of this.agentRoots) {
      const agent = root.userData['agent'] as Agent | undefined;
      if (!agent) continue;

      const state = this.statuses[agent.code] || 'IDLE';
      const departmentColor = (root.userData['departmentColor'] as number) || 0x6dafff;
      const color = state === 'RUNNING' ? 0x39d99b
        : state === 'DIRECTING' ? 0x68c9ff
        : state === 'MEETING' ? 0x9a7be8
        : state === 'ATTENTION' ? 0xff6577
        : departmentColor;

      const light = root.userData['statusLight'] as THREE.Mesh | undefined;
      const material = light?.material as THREE.MeshStandardMaterial | undefined;
      if (material) {
        material.color.setHex(color);
        material.emissive.setHex(color);
      }
      const screen = root.userData['monitorScreen'] as THREE.Mesh | undefined;
      const screenMaterial = screen?.material as THREE.MeshStandardMaterial | undefined;
      if (screenMaterial) {
        screenMaterial.color.setHex(color);
        screenMaterial.emissive.setHex(color);
      }
    }
  }

  private addBuildingBase(): void {
    if (!this.scene || !this.world) return;

    const totalWidth = 3 * this.roomWidth + 2 * this.gapX + 1.2;
    const totalDepth = this.buildingDepth;
    const centerZ = this.buildingCenterZ;

    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(totalWidth + 4, totalDepth + 4),
      new THREE.MeshStandardMaterial({ color: 0x18283a, roughness: 1 })
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.set(0, -0.68, centerZ);
    ground.receiveShadow = true;
    this.world.add(ground);

    const foundation = new THREE.Mesh(
      new THREE.BoxGeometry(totalWidth, 0.62, totalDepth),
      new THREE.MeshStandardMaterial({ color: 0x26384c, roughness: 0.76 })
    );
    foundation.position.set(0, -0.34, centerZ);
    foundation.receiveShadow = true;
    foundation.castShadow = true;
    this.world.add(foundation);

    const mainFloor = new THREE.Mesh(
      new THREE.BoxGeometry(totalWidth - 0.2, 0.12, totalDepth - 0.2),
      new THREE.MeshStandardMaterial({ color: 0xcbd2d4, roughness: 0.94 })
    );
    mainFloor.position.set(0, 0.02, centerZ);
    mainFloor.receiveShadow = true;
    this.world.add(mainFloor);

    const corridorMaterial = new THREE.MeshStandardMaterial({
      color: 0xd9dfe0,
      roughness: 0.88
    });
    const verticalHall = new THREE.Mesh(
      new THREE.BoxGeometry(this.gapX, 0.025, totalDepth - 0.3),
      corridorMaterial
    );
    verticalHall.position.set(0, 0.095, centerZ);
    verticalHall.receiveShadow = true;
    this.world.add(verticalHall);

    const horizontalHall = new THREE.Mesh(
      new THREE.BoxGeometry(totalWidth - 0.3, 0.028, this.gapZ),
      new THREE.MeshStandardMaterial({ color: 0xd4dadb, roughness: 0.94 })
    );
    horizontalHall.position.set(0, 0.105, 0);
    horizontalHall.receiveShadow = true;
    this.world.add(horizontalHall);

    this.addBox(this.world, totalWidth, 0.11, 0.16, 0, 0.17, this.buildingMinZ, 0x526777);
    this.addBox(this.world, totalWidth, 0.11, 0.16, 0, 0.17, this.buildingMaxZ, 0x526777);
    this.addBox(this.world, 0.16, 0.11, totalDepth, -totalWidth / 2, 0.17, centerZ, 0x526777);
    this.addBox(this.world, 0.16, 0.11, totalDepth, totalWidth / 2, 0.17, centerZ, 0x526777);

    const centerLine = new THREE.Mesh(
      new THREE.BoxGeometry(0.035, 0.014, totalDepth - 0.8),
      new THREE.MeshStandardMaterial({ color: 0x9caeb8, roughness: 0.94 })
    );
    centerLine.position.set(0, 0.125, centerZ);
    this.world.add(centerLine);
  }

  private addDepartmentRoom(
    department: Department,
    index: number,
    x: number,
    z: number,
    accent: number,
    doorOnPositiveZ: boolean
  ): void {
    if (!this.world) return;

    // Warm oak floor inside each team area.
    const floor = new THREE.Mesh(
      new THREE.BoxGeometry(this.roomWidth, 0.15, this.roomDepth),
      new THREE.MeshStandardMaterial({
        color: index % 2 === 0 ? 0xd1b58d : 0xcbb08a,
        roughness: 0.82
      })
    );
    floor.position.set(x, 0.13, z);
    floor.receiveShadow = true;
    floor.castShadow = true;
    this.world.add(floor);

    const plankMaterial = new THREE.MeshStandardMaterial({
      color: 0xb99a73,
      roughness: 0.9
    });
    for (let line = 0; line < 12; line++) {
      const plankLine = new THREE.Mesh(
        new THREE.BoxGeometry(this.roomWidth - 0.22, 0.012, 0.018),
        plankMaterial
      );
      plankLine.position.set(
        x,
        0.218,
        z - this.roomDepth / 2 + 0.38 + line * 0.72
      );
      this.world.add(plankLine);
    }

    const wallColor = 0xc8d1d4;
    const glassColor = 0xb8d6e4;

    // Three sides are glazed; the fourth side has a wide entrance facing the corridor.
    const solidWallZ = z + (doorOnPositiveZ ? -1 : 1) * (this.roomDepth / 2);
    this.addWall(x, solidWallZ, this.roomWidth, 'x', wallColor, glassColor);
    this.addWall(x - this.roomWidth / 2, z, this.roomDepth, 'z', wallColor, glassColor);
    this.addWall(x + this.roomWidth / 2, z, this.roomDepth, 'z', wallColor, glassColor);

    const doorZ = z + (doorOnPositiveZ ? 1 : -1) * (this.roomDepth / 2);
    const entranceWidth = 2.8;
    const segmentLength = (this.roomWidth - entranceWidth) / 2;
    this.addWall(
      x - (entranceWidth / 2 + segmentLength / 2),
      doorZ,
      segmentLength,
      'x',
      wallColor,
      glassColor
    );
    this.addWall(
      x + (entranceWidth / 2 + segmentLength / 2),
      doorZ,
      segmentLength,
      'x',
      wallColor,
      glassColor
    );

    // Slim door posts and a matching department-colour lintel.
    this.addBox(this.world, 0.11, 1.48, 0.14, x - entranceWidth / 2, 0.78, doorZ, 0x718697);
    this.addBox(this.world, 0.11, 1.48, 0.14, x + entranceWidth / 2, 0.78, doorZ, 0x718697);
    this.addBox(this.world, entranceWidth + 0.12, 0.09, 0.14, x, 1.5, doorZ, accent);

    const accentStrip = new THREE.Mesh(
      new THREE.BoxGeometry(this.roomWidth - 0.55, 0.026, 0.12),
      new THREE.MeshStandardMaterial({ color: accent, roughness: 0.54 })
    );
    accentStrip.position.set(x, 0.235, solidWallZ + (doorOnPositiveZ ? 0.2 : -0.2));
    this.world.add(accentStrip);

    const title = this.makeLabelSprite(
      this.departmentLabel(department.code).toUpperCase(),
      (department.agent_count || 8) + ' ' + this.t('aiAgents'),
      accent
    );
    title.position.set(x, 2.02, solidWallZ + (doorOnPositiveZ ? 0.24 : -0.24));
    title.scale.set(3.45, 0.56, 1);
    this.world.add(title);

    this.addPlant(x - this.roomWidth / 2 + 0.72, z - this.roomDepth / 2 + 0.72, 0.58);
    this.addPlant(x + this.roomWidth / 2 - 0.72, z + this.roomDepth / 2 - 0.72, 0.58);
  }

  private addWall(
    x: number,
    z: number,
    length: number,
    axis: 'x' | 'z',
    wallColor: number,
    glassColor: number
  ): void {
    if (!this.world) return;

    const lowerGeometry = axis === 'x'
      ? new THREE.BoxGeometry(length, 0.52, 0.13)
      : new THREE.BoxGeometry(0.13, 0.52, length);
    const upperGeometry = axis === 'x'
      ? new THREE.BoxGeometry(length, 0.82, 0.065)
      : new THREE.BoxGeometry(0.065, 0.82, length);
    const railGeometry = axis === 'x'
      ? new THREE.BoxGeometry(length, 0.075, 0.14)
      : new THREE.BoxGeometry(0.14, 0.075, length);

    const lower = new THREE.Mesh(
      lowerGeometry,
      new THREE.MeshStandardMaterial({ color: wallColor, roughness: 0.62 })
    );
    lower.position.set(x, 0.49, z);
    lower.castShadow = true;
    lower.receiveShadow = true;
    this.world.add(lower);

    const glass = new THREE.Mesh(
      upperGeometry,
      new THREE.MeshStandardMaterial({
        color: glassColor,
        roughness: 0.28,
        metalness: 0.12,
        transparent: true,
        opacity: 0.43,
        side: THREE.DoubleSide,
        depthWrite: false
      })
    );
    glass.position.set(x, 1.16, z);
    this.world.add(glass);

    const rail = new THREE.Mesh(
      railGeometry,
      new THREE.MeshStandardMaterial({ color: 0x3e5668, metalness: 0.3, roughness: 0.48 })
    );
    rail.position.set(x, 1.61, z);
    this.world.add(rail);

    const postCount = Math.max(1, Math.floor(length / 2.2));
    for (let post = 0; post <= postCount; post++) {
      const offset = -length / 2 + (length * post) / postCount;
      if (axis === 'x') {
        this.addBox(this.world, 0.075, 1.52, 0.09, x + offset, 0.84, z, 0x536b7c);
      } else {
        this.addBox(this.world, 0.09, 1.52, 0.075, x, 0.84, z + offset, 0x536b7c);
      }
    }
  }

  private addWorkstation(
    agent: Agent,
    x: number,
    z: number,
    departmentColor: number,
    rotation: number,
    doorPosition: THREE.Vector3,
    stagingPosition: THREE.Vector3
  ): void {
    if (!this.world) return;

    const state = this.statuses[agent.code] || 'IDLE';
    const statusColor = state === 'RUNNING' ? 0x39d99b
      : state === 'MEETING' ? 0x9a7be8
      : state === 'ATTENTION' ? 0xff6577
      : departmentColor;

    // Static workstation: desk, monitor and chair stay at the Agent's home position.
    const workstation = new THREE.Group();
    workstation.position.set(x, 0.23, z);
    workstation.rotation.y = rotation;
    workstation.userData['agent'] = agent;
    const deskTop = this.addBox(workstation, 1.55, 0.12, 0.82, 0, 0.91, 0, 0xd1ad7d);
    deskTop.castShadow = true;
    deskTop.receiveShadow = true;

    const deskLegMaterial = new THREE.MeshStandardMaterial({ color: 0x475563, metalness: 0.36, roughness: 0.55 });
    for (const dx of [-0.66, 0.66]) {
      for (const dz of [-0.32, 0.32]) {
        const leg = new THREE.Mesh(new THREE.BoxGeometry(0.065, 0.86, 0.065), deskLegMaterial);
        leg.position.set(dx, 0.43, dz);
        workstation.add(leg);
      }
    }

    this.addBox(workstation, 0.58, 0.39, 0.055, 0, 1.18, -0.29, 0x162a3d);
    const monitorScreen = this.addBox(workstation, 0.5, 0.29, 0.018, 0, 1.19, -0.25, statusColor, true);
    this.addBox(workstation, 0.14, 0.055, 0.12, 0, 0.99, -0.26, 0x667887);
    this.addBox(workstation, 0.62, 0.035, 0.17, 0, 0.99, 0.08, 0x273849);
    this.addBox(workstation, 0.18, 0.035, 0.13, 0.48, 0.99, 0.08, 0x303f4e);

    const chair = new THREE.Group();
    chair.position.set(0, 0, 0.96);
    workstation.add(chair);
    const chairMaterial = new THREE.MeshStandardMaterial({ color: 0x293c4f, roughness: 0.6 });
    const chairSeat = new THREE.Mesh(new THREE.BoxGeometry(0.58, 0.14, 0.56), chairMaterial);
    chairSeat.position.set(0, 0.62, 0.03);
    chair.add(chairSeat);
    const chairBack = new THREE.Mesh(new THREE.BoxGeometry(0.58, 0.68, 0.12), chairMaterial);
    chairBack.position.set(0, 0.95, 0.29);
    chair.add(chairBack);
    const chairStem = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.075, 0.45, 8), deskLegMaterial);
    chairStem.position.set(0, 0.34, 0.04);
    chair.add(chairStem);
    const chairBase = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.065, 10), deskLegMaterial);
    chairBase.position.set(0, 0.1, 0.04);
    chair.add(chairBase);

    // The actor is a separate scene object; moving it never moves the desk.
    const actor = new THREE.Group();
    actor.position.set(x, 0.23, z);
    actor.rotation.y = rotation;
    actor.userData['agent'] = agent;
    actor.userData['departmentColor'] = departmentColor;
    actor.userData['workstation'] = workstation;
    actor.userData['homePosition'] = new THREE.Vector3(x, 0.23, z);
    actor.userData['doorPosition'] = doorPosition.clone();
    actor.userData['stagingPosition'] = stagingPosition.clone();
    actor.userData['homeRotation'] = rotation;
    actor.userData['officeState'] = 'IDLE';

    const shirtColor = new THREE.Color(departmentColor).offsetHSL(
      ((this.hashCode(agent.code) % 9) - 4) * 0.012,
      0.04,
      ((this.hashCode(agent.code) % 5) - 2) * 0.025
    );
    const shirt = new THREE.MeshStandardMaterial({ color: shirtColor, roughness: 0.68 });
    const skin = new THREE.MeshStandardMaterial({ color: 0xd8ad88, roughness: 0.8 });
    const pants = new THREE.MeshStandardMaterial({ color: 0x344356, roughness: 0.86 });
    const hair = new THREE.MeshStandardMaterial({
      color: [0x352923, 0x222b35, 0x5c4130, 0x171d27][this.hashCode(agent.code) % 4],
      roughness: 0.92
    });

    // Seated pose is visible while the Agent works at a desk or attends the meeting.
    const sittingPose = new THREE.Group();
    const torso = new THREE.Mesh(new THREE.CapsuleGeometry(0.22, 0.34, 4, 9), shirt);
    torso.position.set(0, 0.99, 0.72);
    torso.rotation.x = -0.18;
    torso.castShadow = true;
    sittingPose.add(torso);

    const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.085, 0.15, 10), skin);
    neck.position.set(0, 1.25, 0.67);
    sittingPose.add(neck);

    const head = new THREE.Mesh(new THREE.SphereGeometry(0.18, 18, 14), skin);
    head.position.set(0, 1.43, 0.65);
    head.castShadow = true;
    sittingPose.add(head);
    actor.userData['sittingHead'] = head;

    const hairCap = new THREE.Mesh(new THREE.SphereGeometry(0.184, 16, 10, 0, Math.PI * 2, 0, Math.PI * 0.52), hair);
    hairCap.position.set(0, 1.47, 0.65);
    sittingPose.add(hairCap);

    this.addLimb(sittingPose, new THREE.Vector3(-0.18, 1.12, 0.68), new THREE.Vector3(-0.24, 0.98, 0.24), 0.085, shirt);
    this.addLimb(sittingPose, new THREE.Vector3(0.18, 1.12, 0.68), new THREE.Vector3(0.24, 0.98, 0.24), 0.085, shirt);
    this.addLimb(sittingPose, new THREE.Vector3(-0.24, 0.98, 0.24), new THREE.Vector3(-0.17, 0.98, 0.12), 0.055, skin);
    this.addLimb(sittingPose, new THREE.Vector3(0.24, 0.98, 0.24), new THREE.Vector3(0.17, 0.98, 0.12), 0.055, skin);
    this.addLimb(sittingPose, new THREE.Vector3(-0.12, 0.79, 0.8), new THREE.Vector3(-0.12, 0.61, 0.42), 0.11, pants);
    this.addLimb(sittingPose, new THREE.Vector3(0.12, 0.79, 0.8), new THREE.Vector3(0.12, 0.61, 0.42), 0.11, pants);
    this.addBox(sittingPose, 0.2, 0.11, 0.3, -0.12, 0.53, 0.28, 0x202a35);
    this.addBox(sittingPose, 0.2, 0.11, 0.3, 0.12, 0.53, 0.28, 0x202a35);

    // Upright walk cycle is switched on while travelling between rooms.
    const walkingPose = new THREE.Group();
    const walkingTorso = new THREE.Mesh(new THREE.CapsuleGeometry(0.23, 0.48, 4, 10), shirt);
    walkingTorso.position.set(0, 1.23, 0.58);
    walkingTorso.castShadow = true;
    walkingPose.add(walkingTorso);

    const walkingNeck = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.085, 0.15, 10), skin);
    walkingNeck.position.set(0, 1.62, 0.58);
    walkingPose.add(walkingNeck);

    const walkingHead = new THREE.Mesh(new THREE.SphereGeometry(0.18, 18, 14), skin);
    walkingHead.position.set(0, 1.82, 0.58);
    walkingHead.castShadow = true;
    walkingPose.add(walkingHead);
    actor.userData['walkingHead'] = walkingHead;
    const walkingHair = new THREE.Mesh(new THREE.SphereGeometry(0.184, 16, 10, 0, Math.PI * 2, 0, Math.PI * 0.52), hair);
    walkingHair.position.set(0, 1.86, 0.58);
    walkingPose.add(walkingHair);

    const leftArm = new THREE.Group();
    leftArm.position.set(-0.23, 1.43, 0.58);
    this.addLimb(leftArm, new THREE.Vector3(0, 0, 0), new THREE.Vector3(-0.08, -0.34, 0.02), 0.085, shirt);
    this.addLimb(leftArm, new THREE.Vector3(-0.08, -0.34, 0.02), new THREE.Vector3(-0.06, -0.62, 0.12), 0.06, skin);
    walkingPose.add(leftArm);

    const rightArm = new THREE.Group();
    rightArm.position.set(0.23, 1.43, 0.58);
    this.addLimb(rightArm, new THREE.Vector3(0, 0, 0), new THREE.Vector3(0.08, -0.34, 0.02), 0.085, shirt);
    this.addLimb(rightArm, new THREE.Vector3(0.08, -0.34, 0.02), new THREE.Vector3(0.06, -0.62, 0.12), 0.06, skin);
    walkingPose.add(rightArm);

    const leftLeg = new THREE.Group();
    leftLeg.position.set(-0.12, 0.94, 0.58);
    this.addLimb(leftLeg, new THREE.Vector3(0, 0, 0), new THREE.Vector3(-0.015, -0.38, 0.015), 0.105, pants);
    this.addLimb(leftLeg, new THREE.Vector3(-0.015, -0.38, 0.015), new THREE.Vector3(-0.015, -0.78, 0.055), 0.075, pants);
    this.addBox(leftLeg, 0.2, 0.11, 0.31, -0.015, -0.82, 0.15, 0x202a35);

    const rightLeg = new THREE.Group();
    rightLeg.position.set(0.12, 0.94, 0.58);
    this.addLimb(rightLeg, new THREE.Vector3(0, 0, 0), new THREE.Vector3(0.015, -0.38, 0.015), 0.105, pants);
    this.addLimb(rightLeg, new THREE.Vector3(0.015, -0.38, 0.015), new THREE.Vector3(0.015, -0.78, 0.055), 0.075, pants);
    this.addBox(rightLeg, 0.2, 0.11, 0.31, 0.015, -0.82, 0.15, 0x202a35);
    walkingPose.add(leftLeg);
    walkingPose.add(rightLeg);
    walkingPose.visible = false;

    actor.add(sittingPose);
    actor.add(walkingPose);
    actor.userData['sittingPose'] = sittingPose;
    actor.userData['walkingPose'] = walkingPose;
    actor.userData['walkingHead'] = walkingHead;
    actor.userData['walkArms'] = [leftArm, rightArm];
    actor.userData['walkLegs'] = [leftLeg, rightLeg];

    const selectionMarker = new THREE.Mesh(
      new THREE.RingGeometry(0.76, 0.9, 40),
      new THREE.MeshBasicMaterial({
        color: 0x8bd5ff,
        side: THREE.DoubleSide,
        transparent: true,
        opacity: 0.95
      })
    );
    selectionMarker.rotation.x = -Math.PI / 2;
    selectionMarker.position.set(0, 0.025, 0.48);
    selectionMarker.visible = false;
    actor.userData['selectionMarker'] = selectionMarker;
    actor.add(selectionMarker);

    const statusLight = new THREE.Mesh(
      new THREE.SphereGeometry(0.075, 12, 10),
      new THREE.MeshStandardMaterial({ color: statusColor, emissive: statusColor, emissiveIntensity: 1.0 })
    );
    statusLight.position.set(0.62, 1.33, -0.28);
    workstation.add(statusLight);
    actor.userData['statusLight'] = statusLight;
    actor.userData['monitorScreen'] = monitorScreen;

    const activityHalo = new THREE.Mesh(
      new THREE.RingGeometry(0.38, 0.52, 40),
      new THREE.MeshBasicMaterial({
        color: 0x39d99b, transparent: true, opacity: 0.72,
        side: THREE.DoubleSide, depthWrite: false
      })
    );
    activityHalo.rotation.x = -Math.PI / 2;
    activityHalo.position.set(0, -0.14, 0);
    activityHalo.visible = false;
    actor.userData['activityHalo'] = activityHalo;
    actor.add(activityHalo);

    const activityMarker = this.makeLabelSprite('', '', 0x39d99b);
    activityMarker.position.set(0, 2.95, 0.72);
    activityMarker.scale.set(2.75, 0.62, 1);
    activityMarker.visible = false;
    actor.userData['activityMarker'] = activityMarker;
    actor.add(activityMarker);

    const nameplate = this.makeLabelSprite(this.truncate(this.agentLabel(agent.name), 22), agent.code.toUpperCase(), statusColor);
    nameplate.position.set(0, 2.22, 0.72);
    nameplate.scale.set(2.05, 0.58, 1);
    nameplate.visible = false;
    actor.userData['nameplate'] = nameplate;
    actor.add(nameplate);

    this.world.add(workstation);
    this.world.add(actor);
    this.agentRoots.push(actor);
  }

  private addMeetingRoom(): void {
    if (!this.world) return;
    const z = this.meetingRoomCenterZ;
    const width = this.meetingRoomWidth;
    const depth = this.meetingRoomDepth;
    const wallColor = 0xc8d1d4;
    const glassColor = 0xb8d6e4;

    // Separate navy-carpet conference suite, enclosed by low glass partitions.
    const floor = new THREE.Mesh(
      new THREE.BoxGeometry(width, 0.15, depth),
      new THREE.MeshStandardMaterial({ color: 0x17253b, roughness: 0.94 })
    );
    floor.position.set(0, 0.14, z);
    floor.receiveShadow = true;
    this.world.add(floor);

    // Rear and side glazing; the front wall has a wide entrance onto the main corridor.
    this.addWall(-width / 2, z, depth, 'z', wallColor, glassColor);
    this.addWall(width / 2, z, depth, 'z', wallColor, glassColor);
    this.addWall(0, z + depth / 2, width, 'x', wallColor, glassColor);
    const entranceWidth = 3.2;
    const entranceSegment = (width - entranceWidth) / 2;
    this.addWall(
      -(entranceWidth / 2 + entranceSegment / 2),
      z - depth / 2,
      entranceSegment,
      'x',
      wallColor,
      glassColor
    );
    this.addWall(
      entranceWidth / 2 + entranceSegment / 2,
      z - depth / 2,
      entranceSegment,
      'x',
      wallColor,
      glassColor
    );

    this.addBox(this.world, 7.0, 0.18, 1.65, 0, 0.98, z, 0x526b82);
    for (const x of [-3.1, 3.1]) {
      for (const dz of [-0.55, 0.55]) {
        this.addBox(this.world, 0.12, 0.88, 0.12, x, 0.51, z + dz, 0x435968);
      }
    }

    this.addBox(this.world, 4.2, 1.5, 0.14, 0, 2.15, z + depth / 2 - 0.34, 0x132b3f, true);
    this.addBox(this.world, 3.85, 1.15, 0.025, 0, 2.16, z + depth / 2 - 0.25, 0x28638a, true);

    for (let i = 0; i < 8; i++) {
      const seat = this.getMeetingSeat(i);
      const side = i < 4 ? -1 : 1;
      const chairZ = seat.z - side * 0.72;
      const chairMaterial = new THREE.MeshStandardMaterial({ color: 0x304b61, roughness: 0.62 });
      const chair = new THREE.Mesh(new THREE.BoxGeometry(0.92, 0.14, 0.82), chairMaterial);
      chair.position.set(seat.x, 0.64, chairZ);
      chair.castShadow = true;
      this.world.add(chair);
      const back = new THREE.Mesh(new THREE.BoxGeometry(0.92, 0.82, 0.12), chairMaterial);
      back.position.set(seat.x, 1.05, chairZ + side * 0.35);
      back.castShadow = true;
      this.world.add(back);
      const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.09, 0.48, 10), chairMaterial);
      stem.position.set(seat.x, 0.34, chairZ);
      this.world.add(stem);
    }

    const title = this.makeLabelSprite(
      this.t('meetingRoomTitle'),
      this.t('meetingRoomSubtitle'),
      0x83d3ff
    );
    title.position.set(0, 2.45, z - depth / 2 + 0.52);
    title.scale.set(3.7, 0.62, 1);
    this.world.add(title);

    this.addPlant(-width / 2 + 0.55, z - depth / 2 + 0.55, 0.58);
    this.addPlant(width / 2 - 0.55, z + depth / 2 - 0.55, 0.58);
  }

  private getMeetingSeat(index: number): THREE.Vector3 {
    const seatXs = [-4.65, -1.55, 1.55, 4.65];
    const normalized = Math.max(0, Math.min(index, 7));
    const x = seatXs[normalized % 4];
    const z = this.meetingRoomCenterZ + (normalized < 4 ? -1.9 : 1.9);
    return new THREE.Vector3(x, 0.23, z);
  }

  private applyOfficeEvents(): void {
    if (!this.agentRoots.length || !this.events.length) return;

    const orderedEvents = [...this.events].sort((a, b) => a.id - b.id);
    if (!this.initializedOfficeEventCursor) {
      // Ignore old activity already in the database, but replay events from a
      // task that was submitted just before the Office finished initializing.
      const recentCutoff = Date.now() - 30000;
      for (const event of orderedEvents) {
        const createdAt = new Date(event.created_at).getTime();
        if (Number.isFinite(createdAt) && createdAt < recentCutoff) {
          this.lastProcessedOfficeEventId = Math.max(
            this.lastProcessedOfficeEventId,
            event.id
          );
        }
      }
      this.initializedOfficeEventCursor = true;
    }

    for (const event of orderedEvents) {
      if (event.id <= this.lastProcessedOfficeEventId) continue;
      this.lastProcessedOfficeEventId = event.id;

      const actor = this.agentRoots.find(root => {
        const agent = root.userData['agent'] as Agent | undefined;
        return agent?.code === event.agent_code;
      });
      if (!actor) continue;

      const detail = event.detail || {};
      const stage = String(detail['stage'] || '');
      const seatIndex = Number(detail['seat_index'] ?? 0);

      if (event.event_type === 'TASK_STARTED' && stage === 'planning') {
        // Project Manager stands up and walks to the briefing podium as soon
        // as planning begins, while the LLM is still thinking.
        this.moveAgentToCommandPoint(actor);
      } else if (event.event_type === 'PLAN_CREATED' && stage === 'planning') {
        // After assigning the team, the Project Manager leads them to the room.
        this.moveAgentToMeeting(actor, 0);
      } else if (event.event_type === 'PM_DIRECTING_COMPLETED') {
        this.returnAgentToDesk(actor, 'IDLE');
      } else if (event.event_type === 'MEETING_STARTED') {
        actor.userData['isSpeaking'] = false;
        this.moveAgentToMeeting(
          actor,
          Number.isFinite(seatIndex) ? seatIndex : 0
        );
      } else if (event.event_type === 'MEETING_SPEAKING') {
        actor.userData['isSpeaking'] = true;
      } else if (event.event_type === 'MEETING_CONTRIBUTION') {
        actor.userData['isSpeaking'] = false;
      } else if (event.event_type === 'MEETING_ENDED') {
        actor.userData['isSpeaking'] = false;
        this.returnAgentToDesk(actor, 'IDLE');
      } else if (event.event_type === 'TASK_STARTED') {
        this.returnAgentToDesk(actor, 'WORKING');
      } else if (event.event_type === 'TASK_COMPLETED') {
        this.returnAgentToDesk(actor, 'IDLE');
      } else if (event.event_type === 'TASK_FAILED') {
        actor.userData['isSpeaking'] = false;
        this.returnAgentToDesk(actor, 'ATTENTION');
      }
    }
  }

  private moveAgentToCommandPoint(actor: THREE.Group): void {
    const currentMotion = actor.userData['motion'] as AgentMotion | null;
    if (actor.userData['officeState'] === 'DIRECTING' || currentMotion?.state === 'DIRECTING') return;

    const staging = (actor.userData['stagingPosition'] as THREE.Vector3).clone();
    const door = (actor.userData['doorPosition'] as THREE.Vector3).clone();
    const commandPoint = new THREE.Vector3(-2.15, 0.23, 1.35);
    this.startAgentMotion(
      actor,
      [staging, door, new THREE.Vector3(0, 0.23, 0), commandPoint],
      'DIRECTING',
      0,
      'DIRECTING'
    );
  }

  private moveAgentFromCommandToMeeting(actor: THREE.Group, seatIndex: number): void {
    const target = this.getMeetingSeat(seatIndex);
    const meetingDoor = new THREE.Vector3(
      0, 0.23, this.meetingRoomCenterZ - this.meetingRoomDepth / 2 - 0.65
    );
    this.startAgentMotion(
      actor,
      [actor.position.clone(), new THREE.Vector3(0, 0.23, 0), meetingDoor, target],
      'MEETING',
      seatIndex < 4 ? 0 : Math.PI
    );
  }

  private moveAgentToMeeting(actor: THREE.Group, seatIndex: number): void {
    const currentMotion = actor.userData['motion'] as AgentMotion | null;
    if (actor.userData['officeState'] === 'MEETING' || currentMotion?.state === 'MEETING') return;
    if (actor.userData['officeState'] === 'DIRECTING' || currentMotion?.state === 'DIRECTING') {
      this.moveAgentFromCommandToMeeting(actor, seatIndex);
      return;
    }
    const door = (actor.userData['doorPosition'] as THREE.Vector3).clone();
    const meetingDoor = new THREE.Vector3(
      0, 0.23, this.meetingRoomCenterZ - this.meetingRoomDepth / 2 - 0.65
    );
    const target = this.getMeetingSeat(seatIndex);
    const staging = (actor.userData['stagingPosition'] as THREE.Vector3).clone();
    this.startAgentMotion(
      actor,
      [staging, door, new THREE.Vector3(0, 0.23, 0), meetingDoor, target],
      'MEETING',
      seatIndex < 4 ? 0 : Math.PI
    );
  }

  private returnAgentToDesk(actor: THREE.Group, finalState: string): void {
    const currentMotion = actor.userData['motion'] as AgentMotion | null;
    if (actor.userData['officeState'] === 'RETURNING' || currentMotion?.state === 'RETURNING') {
      if (currentMotion && finalState === 'WORKING') currentMotion.finalOfficeState = 'WORKING';
      if (currentMotion && finalState === 'ATTENTION') currentMotion.finalOfficeState = 'ATTENTION';
      if (currentMotion && finalState === 'IDLE') currentMotion.finalOfficeState = 'IDLE';
      return;
    }
    const home = (actor.userData['homePosition'] as THREE.Vector3).clone();
    const door = (actor.userData['doorPosition'] as THREE.Vector3).clone();
    const staging = (actor.userData['stagingPosition'] as THREE.Vector3).clone();
    const meetingDoor = new THREE.Vector3(
      0, 0.23, this.meetingRoomCenterZ - this.meetingRoomDepth / 2 - 0.65
    );
    if (actor.position.distanceTo(home) < 0.2) {
      actor.userData['officeState'] = finalState;
      actor.userData['motion'] = null;
      return;
    }
    const wasWalkingToMeeting = currentMotion?.state === 'MEETING';
    const wasDirecting = actor.userData['officeState'] === 'DIRECTING' || currentMotion?.state === 'DIRECTING';
    const route = wasWalkingToMeeting
      ? [actor.position.clone(), staging, door, home]
      : wasDirecting
        ? [actor.position.clone(), new THREE.Vector3(0, 0.23, 0), door, staging, home]
        : [meetingDoor, new THREE.Vector3(0, 0.23, 0), door, staging, home];
    this.startAgentMotion(
      actor,
      route,
      'RETURNING',
      Number(actor.userData['homeRotation'] || 0),
      finalState
    );
  }

  private startAgentMotion(
    actor: THREE.Group,
    waypoints: THREE.Vector3[],
    state: 'DIRECTING' | 'MEETING' | 'RETURNING',
    finalRotation: number,
    finalOfficeState?: string
  ): void {
    const filtered = waypoints.filter((point, index) =>
      index === 0 || point.distanceTo(waypoints[index - 1]) > 0.25
    );
    if (!filtered.length) return;
    actor.userData['motion'] = {
      waypoints: filtered,
      segmentIndex: 0,
      state,
      finalRotation,
      finalOfficeState,
      speed: 3.1
    } as AgentMotion;
    const sittingPose = actor.userData['sittingPose'] as THREE.Group | undefined;
    const walkingPose = actor.userData['walkingPose'] as THREE.Group | undefined;
    if (sittingPose) sittingPose.visible = false;
    if (walkingPose) walkingPose.visible = true;
    actor.userData['officeState'] = state;
  }

  private updateAgentAnimations(delta: number): void {
    this.animationElapsed += delta;
    for (const actor of this.agentRoots) {
      const motion = actor.userData['motion'] as AgentMotion | null;
      const speaking = actor.userData['isSpeaking'] === true &&
        actor.userData['officeState'] === 'MEETING' && !motion;
      const sittingHead = actor.userData['sittingHead'] as THREE.Object3D | undefined;
      const walkingHead = actor.userData['walkingHead'] as THREE.Object3D | undefined;
      if (walkingHead) {
        const directing = actor.userData['officeState'] === 'DIRECTING' && !motion;
        walkingHead.rotation.x = directing ? Math.sin(this.animationElapsed * 2.8) * 0.055 : 0;
        walkingHead.rotation.y = directing ? Math.sin(this.animationElapsed * 1.9) * 0.045 : 0;
      }
      if (sittingHead) {
        sittingHead.rotation.x = speaking ? Math.sin(this.animationElapsed * 4.5) * 0.075 : 0;
        sittingHead.rotation.y = speaking ? Math.sin(this.animationElapsed * 2.8) * 0.07 : 0;
      }
      if (!motion) continue;

      const target = motion.waypoints[motion.segmentIndex];
      if (!target) {
        actor.userData['motion'] = null;
        continue;
      }
      const direction = target.clone().sub(actor.position);
      const distance = direction.length();
      const step = motion.speed * delta;
      if (distance <= Math.max(step, 0.045)) {
        actor.position.copy(target);
        motion.segmentIndex += 1;
        if (motion.segmentIndex >= motion.waypoints.length) {
          actor.rotation.y = motion.finalRotation;
          actor.userData['motion'] = null;
          const sittingPose = actor.userData['sittingPose'] as THREE.Group | undefined;
          const walkingPose = actor.userData['walkingPose'] as THREE.Group | undefined;
          const remainsStanding = motion.state === 'DIRECTING';
          if (sittingPose) sittingPose.visible = !remainsStanding;
          if (walkingPose) walkingPose.visible = remainsStanding;
          for (const limb of (actor.userData['walkArms'] as THREE.Group[] | undefined) || []) limb.rotation.x = 0;
          for (const limb of (actor.userData['walkLegs'] as THREE.Group[] | undefined) || []) limb.rotation.x = 0;
          actor.userData['officeState'] = motion.finalOfficeState || (motion.state === 'MEETING' ? 'MEETING' : 'WORKING');
        }
      } else if (distance > 0) {
        direction.normalize();
        actor.position.addScaledVector(direction, step);
        const stride = Math.sin(this.animationElapsed * 10);
        actor.position.y = 0.23 + Math.abs(stride) * 0.045;
        actor.rotation.y = Math.atan2(-direction.x, -direction.z);

        const arms = (actor.userData['walkArms'] as THREE.Group[] | undefined) || [];
        const legs = (actor.userData['walkLegs'] as THREE.Group[] | undefined) || [];
        if (arms.length >= 2) {
          arms[0].rotation.x = stride * 0.48;
          arms[1].rotation.x = -stride * 0.48;
        }
        if (legs.length >= 2) {
          legs[0].rotation.x = -stride * 0.58;
          legs[1].rotation.x = stride * 0.58;
        }
      }
    }
  }

  private addCentralHub(): void {
    if (!this.world) return;

    const base = new THREE.Mesh(
      new THREE.BoxGeometry(1.5, 0.2, 1.5),
      new THREE.MeshStandardMaterial({ color: 0x344f64, roughness: 0.55, metalness: 0.24 })
    );
    base.position.set(0, 0.2, 0);
    base.castShadow = true;
    base.receiveShadow = true;
    this.world.add(base);

    const core = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.34, 1),
      new THREE.MeshStandardMaterial({
        color: 0x83d3ff,
        emissive: 0x236caa,
        emissiveIntensity: 1.0,
        metalness: 0.48,
        roughness: 0.28
      })
    );
    core.position.set(0, 0.78, 0);
    this.world.add(core);

    const label = this.makeLabelSprite('AVCO HEADQUARTERS', 'ONE COMPANY  •  SIX TEAMS  •  48 AGENTS', 0x70c8ff);
    label.position.set(0, 1.9, 0);
    label.scale.set(2.9, 0.5, 1);
    this.world.add(label);

    this.addBox(this.world, 1.15, 0.18, 0.82, -2.15, 0.18, 0.8, 0x34566f);
    this.addBox(this.world, 0.12, 1.25, 0.12, -2.15, 0.84, 0.48, 0x587b94);
    this.addBox(this.world, 1.65, 0.82, 0.08, -2.15, 1.62, 0.48, 0x173c58, true);
    this.addBox(this.world, 1.4, 0.58, 0.025, -2.15, 1.62, 0.43, 0x2681b5, true);
    const briefingLabel = this.makeLabelSprite(
      'PROJECT MANAGER',
      'BRIEFING  •  TASK DISPATCH',
      0x83d3ff
    );
    briefingLabel.position.set(-2.15, 2.35, 0.48);
    briefingLabel.scale.set(2.7, 0.48, 1);
    this.world.add(briefingLabel);
  }

  private addCorridorPlants(): void {
    const x = this.roomWidth / 2 + this.gapX / 2;
    const z = this.roomDepth / 2 + this.gapZ / 2;
    this.addPlant(-x, -z, 0.8);
    this.addPlant(x, -z, 0.8);
    this.addPlant(-x, z, 0.8);
    this.addPlant(x, z, 0.8);
  }

  private addPlant(x: number, z: number, scale: number): void {
    if (!this.world) return;

    const pot = new THREE.Mesh(
      new THREE.CylinderGeometry(0.2 * scale, 0.15 * scale, 0.3 * scale, 10),
      new THREE.MeshStandardMaterial({ color: 0x6f8190, roughness: 0.78 })
    );
    pot.position.set(x, 0.34 * scale, z);
    pot.castShadow = true;
    this.world.add(pot);

    const leafMaterial = new THREE.MeshStandardMaterial({ color: 0x3e986f, roughness: 0.82 });
    for (let index = 0; index < 5; index++) {
      const angle = (index / 5) * Math.PI * 2;
      const leaf = new THREE.Mesh(
        new THREE.SphereGeometry(0.18 * scale, 10, 8),
        leafMaterial.clone()
      );
      leaf.scale.set(0.72, 1.55, 0.72);
      leaf.position.set(
        x + Math.cos(angle) * 0.18 * scale,
        0.7 * scale + (index % 2) * 0.12 * scale,
        z + Math.sin(angle) * 0.18 * scale
      );
      leaf.rotation.z = Math.cos(angle) * 0.38;
      leaf.castShadow = true;
      this.world.add(leaf);
    }
  }

  private makeActivityPill(title: string, subtitle: string, accent: number): THREE.Sprite {
    const canvas = document.createElement('canvas');
    canvas.width = 560;
    canvas.height = 112;

    const context = canvas.getContext('2d')!;
    context.clearRect(0, 0, canvas.width, canvas.height);

    const left = 7, top = 7, width = 546, height = 98, radius = 20;
    context.shadowColor = 'rgba(7, 18, 30, 0.24)';
    context.shadowBlur = 10;
    context.shadowOffsetY = 3;
    context.fillStyle = 'rgba(250, 253, 255, 0.98)';
    context.beginPath();
    context.moveTo(left + radius, top);
    context.lineTo(left + width - radius, top);
    context.quadraticCurveTo(left + width, top, left + width, top + radius);
    context.lineTo(left + width, top + height - radius);
    context.quadraticCurveTo(left + width, top + height, left + width - radius, top + height);
    context.lineTo(left + radius, top + height);
    context.quadraticCurveTo(left, top + height, left, top + height - radius);
    context.lineTo(left, top + radius);
    context.quadraticCurveTo(left, top, left + radius, top);
    context.closePath();
    context.fill();
    context.shadowColor = 'transparent';
    context.shadowBlur = 0;
    context.shadowOffsetY = 0;

    const accentText = '#' + accent.toString(16).padStart(6, '0');
    context.fillStyle = accentText;
    context.beginPath();
    context.arc(31, 56, 9, 0, Math.PI * 2);
    context.fill();

    context.textAlign = 'left';
    context.fillStyle = '#172b3d';
    context.font = '800 29px Inter, Arial, sans-serif';
    context.fillText(this.truncate(title, 25), 54, 51, 475);

    context.fillStyle = '#697d8c';
    context.font = '700 18px Inter, Arial, sans-serif';
    context.fillText(this.truncate(subtitle, 25), 54, 79, 475);

    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = this.renderer?.capabilities.getMaxAnisotropy() || 1;

    const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
      map: texture,
      transparent: true,
      depthTest: false,
      depthWrite: false
    }));
    sprite.renderOrder = 13;
    return sprite;
  }

  private makeLabelSprite(title: string, subtitle: string, accent: number): THREE.Sprite {
    const canvas = document.createElement('canvas');
    canvas.width = 640;
    canvas.height = 128;

    const context = canvas.getContext('2d')!;
    context.clearRect(0, 0, canvas.width, canvas.height);

    context.fillStyle = 'rgba(9, 23, 37, 0.94)';
    context.strokeStyle = '#' + accent.toString(16).padStart(6, '0');
    context.lineWidth = 5;
    context.beginPath();
    context.moveTo(20, 6);
    context.lineTo(620, 6);
    context.lineTo(634, 20);
    context.lineTo(634, 108);
    context.lineTo(620, 122);
    context.lineTo(20, 122);
    context.lineTo(6, 108);
    context.lineTo(6, 20);
    context.closePath();
    context.fill();
    context.stroke();

    context.fillStyle = '#' + accent.toString(16).padStart(6, '0');
    context.fillRect(20, 24, 9, 80);

    context.fillStyle = '#f2f7fb';
    context.font = '800 38px Inter, Arial, sans-serif';
    context.fillText(this.truncate(title, 26), 48, 58, 555);

    context.fillStyle = '#9cb3c6';
    context.font = '700 22px Inter, Arial, sans-serif';
    context.fillText(this.truncate(subtitle, 42), 48, 91, 555);

    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = this.renderer?.capabilities.getMaxAnisotropy() || 1;

    const sprite = new THREE.Sprite(new THREE.SpriteMaterial({
      map: texture,
      transparent: true,
      depthTest: false,
      depthWrite: false
    }));
    sprite.renderOrder = 12;
    return sprite;
  }

  private addBox(
    parent: THREE.Group,
    width: number,
    height: number,
    depth: number,
    x: number,
    y: number,
    z: number,
    color: number,
    emissive = false
  ): THREE.Mesh {
    const material = new THREE.MeshStandardMaterial({
      color,
      roughness: emissive ? 0.36 : 0.72,
      metalness: emissive ? 0.22 : 0.08,
      emissive: emissive ? color : 0x000000,
      emissiveIntensity: emissive ? 0.28 : 0
    });
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(width, height, depth), material);
    mesh.position.set(x, y, z);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  }

  private addLimb(
    parent: THREE.Group,
    start: THREE.Vector3,
    end: THREE.Vector3,
    radius: number,
    material: THREE.Material
  ): void {
    const direction = new THREE.Vector3().subVectors(end, start);
    const length = direction.length();
    const limb = new THREE.Mesh(
      new THREE.CylinderGeometry(radius * 0.84, radius, length, 8),
      material
    );
    limb.position.copy(start).add(end).multiplyScalar(0.5);
    limb.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.normalize());
    limb.castShadow = true;
    parent.add(limb);
  }

  private hashCode(value: string): number {
    let hash = 0;
    for (let index = 0; index < value.length; index++) {
      hash = ((hash << 5) - hash + value.charCodeAt(index)) | 0;
    }
    return Math.abs(hash);
  }

  private truncate(value: string, max: number): string {
    return value.length > max ? value.slice(0, max - 1) + '…' : value;
  }


  private focusAgent(code: string): void {
    if (!this.world || !this.camera || !this.controls) return;
    const root = this.agentRoots.find(item => {
      const agent = item.userData['agent'] as Agent | undefined;
      return agent?.code === code;
    });
    if (!root) return;

    const target = new THREE.Vector3();
    root.getWorldPosition(target);
    target.y += 0.9;

    const direction = new THREE.Vector3()
      .subVectors(this.camera.position, this.controls.target)
      .normalize();
    this.controls.target.copy(target);
    this.camera.position.copy(target).addScaledVector(direction, 85);
    this.camera.zoom = 2.35;
    this.camera.near = 0.1;
    this.camera.far = 260;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.isWideView = false;
  }

  private updateSelectedAgentMarker(): void {
    for (const root of this.agentRoots) {
      const agent = root.userData['agent'] as Agent | undefined;
      const marker = root.userData['selectionMarker'] as THREE.Object3D | undefined;
      if (marker) marker.visible = !!agent && agent.code === this.selectedAgentCode;
    }
    this.updateAgentLabelVisibility('');
  }

  toggleAgentNames(): void {
    this.showAllAgentNames = !this.showAllAgentNames;
    this.updateAgentLabelVisibility('');
  }

  private updateAgentLabelVisibility(hoveredCode: string): void {
    const showAll = this.showAllAgentNames;
    for (const root of this.agentRoots) {
      const agent = root.userData['agent'] as Agent | undefined;
      const nameplate = root.userData['nameplate'] as THREE.Sprite | undefined;
      if (nameplate) {
        nameplate.visible = !!agent && (
          agent.code === this.selectedAgentCode ||
          agent.code === hoveredCode ||
          showAll
        );
      }
    }
  }

  private pickAgent(event: MouseEvent): void {
    if (!this.renderer || !this.camera) return;

    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;

    this.pointer.set(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1
    );
    this.raycaster.setFromCamera(this.pointer, this.camera);

    const hit = this.raycaster.intersectObjects(this.agentRoots, true)[0];
    let current: THREE.Object3D | null = hit?.object || null;

    while (current) {
      const agent = current.userData['agent'] as Agent | undefined;
      if (agent) {
        this.agentSelected.emit(agent);
        return;
      }
      current = current.parent;
    }
  }

  private resize(): void {
    const host = this.viewport?.nativeElement;
    if (!host || !this.renderer || !this.camera) return;

    const width = Math.max(host.clientWidth, 1);
    const height = Math.max(host.clientHeight, 1);
    this.renderer.setSize(width, height, false);

    if (this.world && (!this.hasAutoFitted || this.isWideView)) {
      requestAnimationFrame(() => this.fitView());
      return;
    }

    // Keep the current orthographic vertical scale and adapt horizontal framing.
    const frustumHeight = this.camera.top - this.camera.bottom;
    const frustumWidth = frustumHeight * (width / height);
    this.camera.left = -frustumWidth / 2;
    this.camera.right = frustumWidth / 2;
    this.camera.updateProjectionMatrix();
  }

  private disposeObject(object: THREE.Object3D): void {
    object.traverse(child => {
      const mesh = child as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.geometry.dispose();
        const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        materials.forEach(material => {
          if ('map' in material && material.map instanceof THREE.Texture) {
            material.map.dispose();
          }
          material.dispose();
        });
        return;
      }

      const sprite = child as THREE.Sprite;
      if (sprite.isSprite) {
        sprite.material.map?.dispose();
        sprite.material.dispose();
      }
    });
  }
}
