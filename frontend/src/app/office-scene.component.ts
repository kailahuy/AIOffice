import { CommonModule } from '@angular/common';
import {
  AfterViewInit, Component, ElementRef, EventEmitter, Input,
  OnChanges, OnDestroy, Output, SimpleChanges, ViewChild
} from '@angular/core';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RGBELoader } from 'three/addons/loaders/RGBELoader.js';
import { clone as cloneSkinnedModel } from 'three/addons/utils/SkeletonUtils.js';
import type { GLTF } from 'three/addons/loaders/GLTFLoader.js';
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
    <div class="scene-active-task" *ngIf="focusedAssignment as assignment" [class.meeting]="assignment.status === 'MEETING'">
      <span class="scene-active-dot"></span>
      <div class="scene-active-copy">
        <strong>{{ assignment.action || assignment.task_title }}</strong>
        <small>{{ focusedAgentName }} · PROJECT #{{ assignment.project_id }}</small>
      </div>
      <span class="scene-active-state">{{ assignment.status === 'MEETING' ? t('inMeeting') : t('assignmentDoing') }}</span>
    </div>
    <div class="scene-tools">
      <button type="button" (click)="fitView()">⌗ {{ t('allAgents') }}</button>
      <button type="button" (click)="topView()">{{ t('topView') }}</button>
      <button type="button" (click)="toggleAgentNames()">{{ showAllAgentNames ? t('hideNames') : t('showNames') }}</button>
      <button type="button" class="wheel-mode" [class.active]="wheelZoomMode" (click)="toggleWheelZoom()">
        {{ wheelZoomMode ? 'CUỘN: ZOOM 3D' : 'CUỘN: TRANG' }}
      </button>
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
    '.scene-active-task{position:absolute;top:10px;left:50%;transform:translateX(-50%);z-index:4;display:flex;align-items:center;gap:10px;width:min(640px,calc(100% - 28px));min-height:54px;padding:9px 13px;border:1px solid rgba(57,217,155,.62);border-radius:11px;background:rgba(7,27,42,.96);box-shadow:0 10px 28px rgba(5,20,32,.24),0 0 22px rgba(57,217,155,.2);backdrop-filter:blur(12px);pointer-events:none}',
    '.scene-active-task.meeting{border-color:rgba(154,123,232,.72);box-shadow:0 10px 28px rgba(5,20,32,.24),0 0 22px rgba(154,123,232,.2)}',
    '.scene-active-dot{width:10px;height:10px;flex:0 0 10px;border-radius:50%;background:#39d99b;box-shadow:0 0 0 0 rgba(57,217,155,.55);animation:scene-live-pulse 1.7s infinite}',
    '.scene-active-task.meeting .scene-active-dot{background:#b69aff;box-shadow:0 0 0 0 rgba(182,154,255,.55)}',
    '.scene-active-copy{display:grid;gap:3px;min-width:0;flex:1}',
    '.scene-active-copy strong{overflow:hidden;color:#f2fbff;font:800 11px Inter,Arial,sans-serif;text-overflow:ellipsis;white-space:nowrap}',
    '.scene-active-copy small{overflow:hidden;color:#9bb7c9;font:700 8px Inter,Arial,sans-serif;letter-spacing:.35px;text-overflow:ellipsis;white-space:nowrap}',
    '.scene-active-state{flex:0 0 auto;padding:6px 8px;border:1px solid rgba(57,217,155,.35);border-radius:6px;background:rgba(57,217,155,.13);color:#8af0c5;font:800 8px Inter,Arial,sans-serif;white-space:nowrap}',
    '.scene-active-task.meeting .scene-active-state{border-color:rgba(182,154,255,.35);background:rgba(154,123,232,.16);color:#d0c1ff}',
    '@keyframes scene-live-pulse{0%{box-shadow:0 0 0 0 rgba(57,217,155,.5)}70%{box-shadow:0 0 0 8px rgba(57,217,155,0)}100%{box-shadow:0 0 0 0 rgba(57,217,155,0)}}',
    '.scene-tools{position:absolute;left:14px;top:76px;display:flex;flex-wrap:wrap;gap:6px;z-index:3;max-width:calc(100% - 28px)}',
    '.scene-guide{position:absolute;left:14px;bottom:12px;z-index:3;padding:7px 9px;border:1px solid rgba(180,198,212,.75);border-radius:8px;background:rgba(255,255,255,.86);color:#60758b;font:600 8px Inter,Arial,sans-serif;letter-spacing:.2px;pointer-events:none;box-shadow:0 5px 18px rgba(48,69,87,.1);backdrop-filter:blur(10px)}',
    '.scene-tools button{padding:7px 10px;border:1px solid #d0dce5;border-radius:8px;background:rgba(255,255,255,.92);color:#3e5c73;font:700 8px Inter,Arial,sans-serif;letter-spacing:.5px;cursor:pointer;box-shadow:0 5px 16px rgba(48,69,87,.1);backdrop-filter:blur(10px)}',
    '.scene-tools button:hover{border-color:#6fa9e1;background:#eff7ff;color:#2869a8}',
    '.scene-tools button.wheel-mode.active{border-color:#4e88e7;background:#e8f1ff;color:#2869b3}',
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
  @Input() followActiveAgent = false;
  @Input() preferredFollowCode = '';
  @Output() agentSelected = new EventEmitter<Agent>();
  @ViewChild('viewport', { static: true }) viewport!: ElementRef<HTMLDivElement>;

  error = '';
  showAllAgentNames = false;
  wheelZoomMode = false;

  private scene?: THREE.Scene;
  private camera?: THREE.OrthographicCamera;
  private renderer?: THREE.WebGLRenderer;
  private controls?: OrbitControls;
  private world?: THREE.Group;
  private observer?: ResizeObserver;
  private frame = 0;
  private cameraTransitionFrame = 0;
  private hasAutoFitted = false;
  private isWideView = true;
  private lastLabelZoom = -1;
  private activeAssignmentSignature = '';
  private agentStructureKey = '';
  private departmentStructureKey = '';
  private lastProcessedOfficeEventId = 0;
  private initializedOfficeEventCursor = false;
  private animationElapsed = 0;
  private readonly animationClock = new THREE.Timer();
  private readonly agentRoots: THREE.Group[] = [];
  private readonly raycaster = new THREE.Raycaster();
  private readonly pointer = new THREE.Vector2();
  private readonly realisticAgentMixers: THREE.AnimationMixer[] = [];
  private readonly gltfLoader = new GLTFLoader();
  private readonly realisticModelCache = new Map<string, Promise<GLTF>>();
  private readonly hdriLoader = new RGBELoader();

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

  get focusedAssignment(): CompanyAssignment | null {
    const active = this.activeAssignments.filter(
      assignment => assignment.status === 'RUNNING' || assignment.status === 'MEETING'
    );
    if (this.selectedAgentCode) {
      return active.find(assignment => assignment.agent_code === this.selectedAgentCode) || null;
    }
    return active.find(assignment => assignment.status === 'RUNNING')
      || active.find(assignment => assignment.status === 'MEETING')
      || null;
  }

  get focusedAgentName(): string {
    const assignment = this.focusedAssignment;
    if (!assignment) return '';
    const name = this.agents.find(agent => agent.code === assignment.agent_code)?.name
      || assignment.agent_name
      || assignment.agent_code;
    return this.agentLabel(name);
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
    if (
      this.renderer &&
      (changes['followActiveAgent'] || changes['preferredFollowCode'])
    ) {
      if (this.preferredFollowCode) {
        requestAnimationFrame(() => this.focusAgent(this.preferredFollowCode));
      } else if (this.followActiveAgent) {
        this.followCurrentAssignment();
      }
    }
    if (this.renderer && changes['fitRequest'] && this.fitRequest > 0) {
      requestAnimationFrame(() => this.fitView());
    }
  }

  ngOnDestroy(): void {
    cancelAnimationFrame(this.frame);
    cancelAnimationFrame(this.cameraTransitionFrame);
    this.observer?.disconnect();
    this.controls?.removeEventListener('start', this.onControlsStart);
    this.controls?.dispose();

    if (this.world) {
      this.scene?.remove(this.world);
      this.disposeObject(this.world);
    }

    this.renderer?.dispose();
    this.renderer?.domElement.removeEventListener('contextmenu', this.preventContextMenu);
    this.renderer?.domElement.removeEventListener('wheel', this.onWheel);
    this.renderer?.domElement.remove();
    this.realisticAgentMixers.length = 0;
  }

  private async replaceAgentWithModel(agent: Agent, actor: THREE.Group, modelUrl: string): Promise<void> {
    let cached = this.realisticModelCache.get(modelUrl);
    if (!cached) {
      cached = this.gltfLoader.loadAsync(modelUrl);
      this.realisticModelCache.set(modelUrl, cached);
    }
    const gltf = await cached;
    const model = cloneSkinnedModel(gltf.scene);
    const originalBox = new THREE.Box3().setFromObject(model);
    const size = originalBox.getSize(new THREE.Vector3());
    if (!Number.isFinite(size.y) || size.y <= 0) throw new Error(`Invalid model dimensions: ${modelUrl}`);
    const targetHeight = 1.68;
    const scale = targetHeight / size.y;
    const center = originalBox.getCenter(new THREE.Vector3());
    model.scale.setScalar(scale);
    model.position.set(-center.x * scale, -originalBox.min.y * scale + 0.08, -center.z * scale + 0.72);
    model.rotation.y = Math.PI;
    model.traverse(object => {
      const mesh = object as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.castShadow = true;
        mesh.receiveShadow = true;
      }
    });

    const sittingPose = actor.userData['sittingPose'] as THREE.Group | undefined;
    const walkingPose = actor.userData['walkingPose'] as THREE.Group | undefined;
    if (sittingPose) sittingPose.visible = false;
    if (walkingPose) walkingPose.visible = false;
    actor.userData['realisticModel'] = model;
    model.visible = !['IDLE', 'WORKING'].includes(String(actor.userData['officeState']));
    actor.add(model);

    const realisticIndex = Math.abs(this.hashCode(agent.code)) % 6;
    if (gltf.animations.length && realisticIndex === 0) {
      const mixer = new THREE.AnimationMixer(model);
      const idle = gltf.animations.find(clip => /idle|stand|sit/i.test(clip.name)) || gltf.animations[0];
      const action = mixer.clipAction(idle);
      action.timeScale = 0.45;
      action.play();
      this.realisticAgentMixers.push(mixer);
    }
    actor.userData['realisticAgentCode'] = agent.code;
  }

  private async addSeatedWorkstationModel(actor: THREE.Group, workstation: THREE.Group): Promise<void> {
    const url = '/models/seated-office-worker.glb';
    let cached = this.realisticModelCache.get(url);
    if (!cached) {
      cached = this.gltfLoader.loadAsync(url);
      this.realisticModelCache.set(url, cached);
    }
    const gltf = await cached;
    const model = cloneSkinnedModel(gltf.scene);
    const box = new THREE.Box3().setFromObject(model);
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    const scale = Math.min(2.05 / size.x, 1.65 / size.y, 2.15 / size.z);
    model.scale.setScalar(scale);
    model.position.set(-center.x * scale, -box.min.y * scale, -center.z * scale);
    model.rotation.y = 0;
    model.traverse(object => {
      const mesh = object as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.castShadow = true;
        mesh.receiveShadow = true;
      }
    });
    const primitiveChildren = [...workstation.children];
    primitiveChildren.forEach(child => { child.visible = false; });
    workstation.userData['primitiveChildren'] = primitiveChildren;
    workstation.userData['seatedModel'] = model;
    workstation.add(model);
    actor.userData['seatedModel'] = model;
    model.visible = ['IDLE', 'WORKING'].includes(String(actor.userData['officeState']));
  }

  private async addRealisticPlant(url: string, x: number, z: number, height: number): Promise<void> {
    if (!this.world) return;
    let cached = this.realisticModelCache.get(url);
    if (!cached) {
      cached = this.gltfLoader.loadAsync(url);
      this.realisticModelCache.set(url, cached);
    }
    const gltf = await cached;
    const model = cloneSkinnedModel(gltf.scene);
    const box = new THREE.Box3().setFromObject(model);
    const size = box.getSize(new THREE.Vector3());
    const scale = height / size.y;
    const center = box.getCenter(new THREE.Vector3());
    model.scale.setScalar(scale);
    model.position.set(x - center.x * scale, 0.14 - box.min.y * scale, z - center.z * scale);
    model.traverse(object => {
      const mesh = object as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.castShadow = true;
        mesh.receiveShadow = true;
      }
    });
    this.world.add(model);
  }

  private async addNormalizedAsset(
    url: string,
    parent: THREE.Object3D,
    dimensions: THREE.Vector3,
    position: THREE.Vector3,
    rotationY = 0
  ): Promise<THREE.Object3D> {
    let cached = this.realisticModelCache.get(url);
    if (!cached) {
      cached = this.gltfLoader.loadAsync(url);
      this.realisticModelCache.set(url, cached);
    }
    const gltf = await cached;
    const model = cloneSkinnedModel(gltf.scene);
    const box = new THREE.Box3().setFromObject(model);
    const size = box.getSize(new THREE.Vector3());
    const scale = Math.min(dimensions.x / size.x, dimensions.y / size.y, dimensions.z / size.z);
    const center = box.getCenter(new THREE.Vector3());
    model.scale.setScalar(scale);
    model.position.set(
      position.x - center.x * scale,
      position.y - box.min.y * scale,
      position.z - center.z * scale
    );
    model.rotation.y = rotationY;
    model.traverse(object => {
      const mesh = object as THREE.Mesh;
      if (mesh.isMesh) {
        mesh.castShadow = true;
        mesh.receiveShadow = true;
      }
    });
    model.userData['normalizedAsset'] = url;
    parent.add(model);
    return model;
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
    const requiredWidth = (maxRight - minRight) * 0.84;
    const requiredHeight = (maxUp - minUp) * 0.84;
    const viewHeight = Math.max(requiredHeight, requiredWidth / aspect);
    const viewWidth = viewHeight * aspect;
    // The floor's physical center is a more stable visual anchor than projected
    // bounds; projected-bounds centering drifts vertically for this asymmetric HQ.
    const target = center.clone();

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
      this.scene.background = new THREE.Color(0xeef4f8);

      this.camera = new THREE.OrthographicCamera(-24, 24, 24, -24, 0.1, 260);
      this.camera.position.set(34, 38, 43);
      this.camera.lookAt(0, 0, 0);

      this.renderer = new THREE.WebGLRenderer({
        antialias: true,
        powerPreference: 'high-performance'
      });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
      this.renderer.shadowMap.enabled = true;
      this.renderer.shadowMap.type = THREE.VSMShadowMap;
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
      this.renderer.toneMappingExposure = 1.03;
      host.appendChild(this.renderer.domElement);
      const environment = new RoomEnvironment();
      const pmrem = new THREE.PMREMGenerator(this.renderer);
      this.scene.environment = pmrem.fromScene(environment, 0.04).texture;
      this.scene.environmentIntensity = 0.9;
      environment.dispose();
      this.hdriLoader.load('/environments/hausdorf_clear_sky_2k.hdr', texture => {
        if (!this.scene || !this.renderer) return;
        texture.mapping = THREE.EquirectangularReflectionMapping;
        const hdriPmrem = new THREE.PMREMGenerator(this.renderer);
        this.scene.environment = hdriPmrem.fromEquirectangular(texture).texture;
        this.scene.environmentIntensity = 0.62;
        texture.dispose();
        hdriPmrem.dispose();
        pmrem.dispose();
      });

      this.controls = new OrbitControls(this.camera, this.renderer.domElement);
      this.controls.enableDamping = true;
      this.controls.dampingFactor = 0.075;
      this.controls.enablePan = true;
      this.controls.screenSpacePanning = true;
      this.controls.minZoom = 0.45;
      this.controls.maxZoom = 8;
      this.controls.enableZoom = false;
      const touchDevice = window.matchMedia('(pointer: coarse)').matches;
      if (touchDevice) {
        this.controls.enablePan = false;
        this.controls.enableRotate = false;
      }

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

      this.scene.add(new THREE.HemisphereLight(0xf8fcff, 0x9f8f80, 1.65));

      const keyLight = new THREE.DirectionalLight(0xfff2dd, 4.1);
      keyLight.position.set(-20, 38, 24);
      keyLight.castShadow = true;
      keyLight.shadow.mapSize.set(2048, 2048);
      keyLight.shadow.radius = 4;
      keyLight.shadow.blurSamples = 16;
      keyLight.shadow.camera.left = -32;
      keyLight.shadow.camera.right = 32;
      keyLight.shadow.camera.top = 28;
      keyLight.shadow.camera.bottom = -28;
      keyLight.shadow.bias = -0.00025;
      this.scene.add(keyLight);

      const fillLight = new THREE.DirectionalLight(0xb7d9ff, 1.35);
      fillLight.position.set(28, 20, -24);
      this.scene.add(fillLight);

      const ambientAccent = new THREE.PointLight(0x6c9fc9, 22, 48);
      ambientAccent.position.set(0, 9, 0);
      this.scene.add(ambientAccent);

      this.observer = new ResizeObserver(() => this.resize());
      this.observer.observe(host);
      this.resize();

      this.renderer.domElement.style.touchAction = 'pan-y';
      this.renderer.domElement.addEventListener('contextmenu', this.preventContextMenu);
      this.renderer.domElement.addEventListener('wheel', this.onWheel, { passive: false });
      this.renderer.domElement.addEventListener('pointermove', this.onCanvasPointerMove);

      const animate = (): void => {
        this.frame = requestAnimationFrame(animate);
        this.controls?.update();
        this.animationClock.update();
        const delta = Math.min(this.animationClock.getDelta(), 0.05);
        this.updateAgentAnimations(delta);
        this.realisticAgentMixers.forEach(mixer => mixer.update(delta));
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

  private readonly preventContextMenu = (event: MouseEvent): void => event.preventDefault();
  private readonly onControlsStart = (): void => {
    this.isWideView = false;
    cancelAnimationFrame(this.cameraTransitionFrame);
  };
  private readonly onWheel = (event: WheelEvent): void => {
    if (!this.wheelZoomMode && !event.ctrlKey && !event.metaKey && !event.altKey) return;
    event.preventDefault();
    if (event.deltaY < 0) this.zoomIn();
    else if (event.deltaY > 0) this.zoomOut();
  };

  toggleWheelZoom(): void {
    this.wheelZoomMode = !this.wheelZoomMode;
  }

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
    this.addOfficeDecor();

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
      if (
        assignment.status === 'MEETING' &&
        root.userData['officeState'] !== 'MEETING'
      ) {
        const seatIndex = active
          .filter(row => row.status === 'MEETING' && row.project_id === assignment.project_id)
          .findIndex(row => row.agent_code === agent.code);
        this.moveAgentToMeeting(root, Math.max(0, seatIndex));
      } else if (
        assignment.status === 'RUNNING' &&
        root.userData['officeState'] !== 'WORKING'
      ) {
        this.returnAgentToDesk(root, 'WORKING');
      }
      const accent = assignment.status === 'MEETING' ? 0x9a7be8 : 0x39d99b;
      if (halo) {
        const haloMaterial = halo.material as THREE.MeshBasicMaterial;
        haloMaterial.color.setHex(accent);
        haloMaterial.opacity = assignment.status === 'MEETING' ? 0.58 : 0.76;
        halo.visible = true;
      }
      const statusLabel = assignment.status === 'MEETING'
        ? this.t('inMeeting')
        : this.t('assignmentDoing');
      const agentName = this.agentLabel(assignment.agent_name || agent.name);
      const marker = this.makeActivityPill(
        this.truncate(assignment.action || assignment.task_title, 34),
        this.truncate('PROJECT #' + assignment.project_id + ' · ' + agentName, 42),
        accent,
        statusLabel,
      );
      marker.position.set(0, 3.12, 0.72);
      marker.scale.set(3.35, 0.82, 1);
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
      new THREE.MeshStandardMaterial({ color: 0xdce8ee, roughness: 1 })
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.set(0, -0.68, centerZ);
    ground.receiveShadow = true;
    this.world.add(ground);

    const foundation = new THREE.Mesh(
      new THREE.BoxGeometry(totalWidth, 0.62, totalDepth),
      new THREE.MeshStandardMaterial({ color: 0x71838f, roughness: 0.58, metalness: 0.08 })
    );
    foundation.position.set(0, -0.34, centerZ);
    foundation.receiveShadow = true;
    foundation.castShadow = true;
    this.world.add(foundation);

    const mainFloor = new THREE.Mesh(
      new THREE.BoxGeometry(totalWidth - 0.2, 0.12, totalDepth - 0.2),
      new THREE.MeshStandardMaterial({ color: 0xe4e7e3, map: this.makeStoneTexture(), roughness: 0.86 })
    );
    mainFloor.position.set(0, 0.02, centerZ);
    mainFloor.receiveShadow = true;
    this.world.add(mainFloor);

    const corridorMaterial = new THREE.MeshStandardMaterial({
      color: 0xdfe5e3,
      map: this.makeStoneTexture(),
      roughness: 0.78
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
        color: index % 2 === 0 ? 0xcba77d : 0xb98f65,
        map: this.makeWoodTexture(index),
        roughness: 0.62,
        metalness: 0.02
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

    const wallColor = 0xf3f6f7;
    const glassColor = 0xc7e4f0;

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

    const roomMark = this.addBox(
      this.world, 1.25, 0.06, 0.16,
      x, 1.58, solidWallZ + (doorOnPositiveZ ? 0.16 : -0.16),
      accent, true
    );
    roomMark.castShadow = false;

    this.addPlant(x - this.roomWidth / 2 + 0.72, z - this.roomDepth / 2 + 0.72, 0.58);
    this.addPlant(x + this.roomWidth / 2 - 0.72, z + this.roomDepth / 2 - 0.72, 0.58);
    this.addRoomDetails(x, z, accent, doorOnPositiveZ, index);
  }

  private addRoomDetails(
    x: number,
    z: number,
    accent: number,
    doorOnPositiveZ: boolean,
    index: number
  ): void {
    if (!this.world) return;
    const wallZ = z + (doorOnPositiveZ ? -1 : 1) * (this.roomDepth / 2 - 0.18);
    const inward = doorOnPositiveZ ? 1 : -1;

    const rug = new THREE.Mesh(
      new RoundedBoxGeometry(this.roomWidth - 2.5, 0.025, this.roomDepth - 2.8, 3, 0.08),
      new THREE.MeshStandardMaterial({
        color: index % 2 ? 0xc8d5df : 0xd9d3c7,
        roughness: 0.98
      })
    );
    rug.position.set(x, 0.225, z);
    rug.receiveShadow = true;
    this.world.add(rug);

    const cabinetX = x + (index % 2 ? -1 : 1) * (this.roomWidth / 2 - 1.08);
    const cabinet = new THREE.Mesh(
      new RoundedBoxGeometry(1.55, 0.82, 0.34, 4, 0.055),
      new THREE.MeshStandardMaterial({ color: 0xe8edf0, roughness: 0.5, metalness: 0.04 })
    );
    cabinet.position.set(cabinetX, 0.66, wallZ + inward * 0.3);
    cabinet.castShadow = true;
    this.world.add(cabinet);
    for (let row = 0; row < 2; row++) {
      this.addBox(this.world, 1.38, 0.025, 0.025, cabinetX, 0.43 + row * 0.34, wallZ + inward * 0.48, 0x92a1ab);
      this.addBox(this.world, 0.18, 0.035, 0.035, cabinetX, 0.53 + row * 0.34, wallZ + inward * 0.52, accent);
    }

    for (const offset of [-0.34, 0.34]) {
      const frame = this.addBox(
        this.world, 0.52, 0.7, 0.045,
        x + offset * 3.0, 1.12, wallZ + inward * 0.15,
        0x566a79
      );
      frame.castShadow = true;
      this.addBox(
        this.world, 0.43, 0.6, 0.025,
        x + offset * 3.0, 1.12, wallZ + inward * 0.125,
        index % 2 ? 0xd8e8ee : 0xf0d9bd
      );
      this.addBox(
        this.world, 0.2, 0.025, 0.02,
        x + offset * 3.0, 1.2, wallZ + inward * 0.105,
        accent
      );
    }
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
      new THREE.MeshStandardMaterial({ color: 0xcfd9db, roughness: 0.42, metalness: 0.08 })
    );
    lower.position.set(x, 0.49, z);
    lower.castShadow = true;
    lower.receiveShadow = true;
    this.world.add(lower);

    const glass = new THREE.Mesh(
      upperGeometry,
      new THREE.MeshPhysicalMaterial({
        color: glassColor,
        roughness: 0.08,
        metalness: 0.02,
        transparent: true,
        opacity: 0.16,
        transmission: 0.18,
        thickness: 0.04,
        side: THREE.DoubleSide,
        depthWrite: false
      })
    );
    glass.position.set(x, 1.16, z);
    this.world.add(glass);

    const rail = new THREE.Mesh(
      railGeometry,
      new THREE.MeshStandardMaterial({ color: 0x263f52, metalness: 0.58, roughness: 0.28 })
    );
    rail.position.set(x, 1.61, z);
    this.world.add(rail);

    const postCount = Math.max(1, Math.floor(length / 2.2));
    for (let post = 0; post <= postCount; post++) {
      const offset = -length / 2 + (length * post) / postCount;
      if (axis === 'x') {
        this.addBox(this.world, 0.075, 1.52, 0.09, x + offset, 0.84, z, 0x324d60);
      } else {
        this.addBox(this.world, 0.09, 1.52, 0.075, x, 0.84, z + offset, 0x324d60);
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
    const deskTop = new THREE.Mesh(
      new RoundedBoxGeometry(1.55, 0.12, 0.82, 4, 0.045),
      new THREE.MeshStandardMaterial({ color: 0xe1c9a2, roughness: 0.48, metalness: 0.03 })
    );
    deskTop.position.set(0, 0.91, 0);
    workstation.add(deskTop);
    deskTop.castShadow = true;
    deskTop.receiveShadow = true;

    const deskLegMaterial = new THREE.MeshStandardMaterial({ color: 0x61788a, metalness: 0.3, roughness: 0.55 });
    for (const dx of [-0.66, 0.66]) {
      for (const dz of [-0.32, 0.32]) {
        const leg = new THREE.Mesh(new THREE.BoxGeometry(0.065, 0.86, 0.065), deskLegMaterial);
        leg.position.set(dx, 0.43, dz);
        workstation.add(leg);
      }
    }

    this.addBox(workstation, 0.62, 0.39, 0.055, 0, 1.22, -0.29, 0x172536);
    const monitorScreen = this.addBox(workstation, 0.5, 0.29, 0.018, 0, 1.19, -0.25, statusColor, true);
    this.addBox(workstation, 0.12, 0.055, 0.12, 0, 1.0, -0.29, 0x667887);
    this.addBox(workstation, 0.62, 0.035, 0.17, 0, 0.99, 0.08, 0xd8dfe3);
    const keyboardKeys = new THREE.Group();
    keyboardKeys.position.set(0, 1.01, 0.08);
    for (let row = 0; row < 3; row++) {
      for (let column = 0; column < 8; column++) {
        this.addBox(keyboardKeys, 0.055, 0.008, 0.035, (column - 3.5) * 0.07, 0, (row - 1) * 0.045, 0x566675);
      }
    }
    workstation.add(keyboardKeys);
    this.addBox(workstation, 0.18, 0.055, 0.13, 0.48, 1.01, 0.08, 0x9aa8b3);
    const mug = new THREE.Mesh(
      new THREE.CylinderGeometry(0.075, 0.065, 0.15, 18),
      new THREE.MeshStandardMaterial({ color: 0xf8fbfc, roughness: 0.3 })
    );
    mug.position.set(-0.57, 1.045, 0.08);
    workstation.add(mug);
    const notebook = this.addBox(workstation, 0.31, 0.018, 0.38, -0.44, 0.985, -0.15, 0xf3f0df);
    notebook.rotation.y = 0.12;

    const chair = new THREE.Group();
    chair.position.set(0, 0, 0.96);
    workstation.add(chair);
    const chairMaterial = new THREE.MeshStandardMaterial({ color: 0x4a6680, roughness: 0.6 });
    const chairSeat = new THREE.Mesh(new RoundedBoxGeometry(0.62, 0.15, 0.59, 5, 0.12), chairMaterial);
    chairSeat.position.set(0, 0.62, 0.03);
    chair.add(chairSeat);
    const chairBack = new THREE.Mesh(new RoundedBoxGeometry(0.62, 0.78, 0.13, 5, 0.1), chairMaterial);
    chairBack.position.set(0, 0.98, 0.3);
    chair.add(chairBack);
    const chairStem = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.075, 0.45, 8), deskLegMaterial);
    chairStem.position.set(0, 0.34, 0.04);
    chair.add(chairStem);
    const chairBase = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.36, 0.065, 12), deskLegMaterial);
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
    const variant = Math.abs(this.hashCode(agent.code));
    const skin = new THREE.MeshPhysicalMaterial({
      color: [0xf1c7a4, 0xd89f78, 0xb97b59, 0xefd0b5, 0xc88d68][variant % 5],
      roughness: 0.72, metalness: 0, clearcoat: 0.06
    });
    const pants = new THREE.MeshStandardMaterial({
      color: [0x28384a, 0x3d4658, 0x2d2d31, 0x6a4f3d, 0x42546b][variant % 5],
      roughness: 0.82
    });
    const hair = new THREE.MeshStandardMaterial({
      color: [0x241c18, 0x171d27, 0x5a3d2d, 0x29211f, 0x8a694d][variant % 5],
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
    this.addFaceDetails(sittingPose, 0, 1.43, 0.65, skin, hair, variant, true);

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
    this.addFaceDetails(walkingPose, 0, 1.82, 0.58, skin, hair, variant, false);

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
    const modelUrl = '/models/amara-office.glb';
    void this.replaceAgentWithModel(agent, actor, modelUrl).catch(error => {
      console.error(`Unable to load realistic model for ${agent.code}`, error);
    });
    void this.addSeatedWorkstationModel(actor, workstation).catch(error => {
      console.error(`Unable to load seated workstation for ${agent.code}`, error);
    });
  }

  private addMeetingRoom(): void {
    if (!this.world) return;
    const z = this.meetingRoomCenterZ;
    const width = this.meetingRoomWidth;
    const depth = this.meetingRoomDepth;
    const wallColor = 0xf3f6f7;
    const glassColor = 0xc7e4f0;

    // Separate navy-carpet conference suite, enclosed by low glass partitions.
    const floor = new THREE.Mesh(
      new THREE.BoxGeometry(width, 0.15, depth),
      new THREE.MeshStandardMaterial({ color: 0xd8c8b2, roughness: 0.94 })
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

    this.addBox(this.world, 7.0, 0.18, 1.65, 0, 0.98, z, 0xb08b63);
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

    this.addBox(this.world, 2.3, 0.07, 0.16, 0, 1.78, z - depth / 2 + 0.3, 0x5e8ff0, true);

    this.addPlant(-width / 2 + 0.55, z - depth / 2 + 0.55, 0.58);
    this.addPlant(width / 2 - 0.55, z + depth / 2 - 0.55, 0.58);
    void this.addNormalizedAsset(
      '/models/conference-room.glb',
      this.world,
      new THREE.Vector3(width - 1.2, 2.25, depth - 1.1),
      new THREE.Vector3(0, 0.2, z),
      0
    ).then(model => {
      model.userData['showcaseConference'] = true;
    });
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
      this.setAgentVisualPose(actor, false);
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
    if (!actor.userData['realisticModel']) {
      if (sittingPose) sittingPose.visible = false;
      if (walkingPose) walkingPose.visible = true;
    }
    this.setAgentVisualPose(actor, true);
    actor.userData['officeState'] = state;
  }

  private updateAgentAnimations(delta: number): void {
    this.animationElapsed += delta;
    for (const actor of this.agentRoots) {
      const motion = actor.userData['motion'] as AgentMotion | null;
      const speaking = actor.userData['isSpeaking'] === true &&
        actor.userData['officeState'] === 'MEETING' && !motion;
      const working = actor.userData['officeState'] === 'WORKING' && !motion;
      const sittingHead = actor.userData['sittingHead'] as THREE.Object3D | undefined;
      const walkingHead = actor.userData['walkingHead'] as THREE.Object3D | undefined;
      const activityHalo = actor.userData['activityHalo'] as THREE.Mesh | undefined;
      const activityMarker = actor.userData['activityMarker'] as THREE.Sprite | undefined;
      if (activityHalo?.visible) {
        const pulse = 1.48 + Math.sin(this.animationElapsed * 3.2) * 0.13;
        activityHalo.scale.set(pulse, pulse, 1);
        const haloMaterial = activityHalo.material as THREE.MeshBasicMaterial;
        haloMaterial.opacity = 0.52 + (Math.sin(this.animationElapsed * 3.2) + 1) * 0.11;
      }
      if (activityMarker?.visible) {
        activityMarker.position.y = 3.12 + Math.sin(this.animationElapsed * 2.4) * 0.055;
      }
      if (walkingHead) {
        const directing = actor.userData['officeState'] === 'DIRECTING' && !motion;
        walkingHead.rotation.x = directing ? Math.sin(this.animationElapsed * 2.8) * 0.055 : 0;
        walkingHead.rotation.y = directing ? Math.sin(this.animationElapsed * 1.9) * 0.045 : 0;
      }
      if (sittingHead) {
        sittingHead.rotation.x = speaking
          ? Math.sin(this.animationElapsed * 4.5) * 0.075
          : working ? Math.sin(this.animationElapsed * 1.8) * 0.018 : 0;
        sittingHead.rotation.y = speaking
          ? Math.sin(this.animationElapsed * 2.8) * 0.07
          : working ? Math.sin(this.animationElapsed * 1.1) * 0.025 : 0;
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
          if (!actor.userData['realisticModel']) {
            if (sittingPose) sittingPose.visible = !remainsStanding;
            if (walkingPose) walkingPose.visible = remainsStanding;
          }
          this.setAgentVisualPose(actor, motion.state !== 'RETURNING');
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

  private setAgentVisualPose(actor: THREE.Group, moving: boolean): void {
    const standing = actor.userData['realisticModel'] as THREE.Object3D | undefined;
    const seated = actor.userData['seatedModel'] as THREE.Object3D | undefined;
    if (standing) standing.visible = moving;
    if (seated) seated.visible = !moving;
  }

  private addFaceDetails(
    parent: THREE.Group,
    x: number,
    y: number,
    z: number,
    skin: THREE.Material,
    hair: THREE.Material,
    variant: number,
    seated: boolean
  ): void {
    const eyeWhite = new THREE.MeshStandardMaterial({ color: 0xf8fbff, roughness: 0.42 });
    const iris = new THREE.MeshStandardMaterial({ color: variant % 2 ? 0x493429 : 0x263f52, roughness: 0.4 });
    const lip = new THREE.MeshStandardMaterial({ color: 0xa65f58, roughness: 0.78 });
    const faceDirection = -1;
    const faceZ = z + faceDirection * 0.165;

    for (const side of [-1, 1]) {
      const eye = new THREE.Mesh(new THREE.SphereGeometry(0.031, 12, 8), eyeWhite);
      eye.scale.set(1.12, 0.62, 0.38);
      eye.position.set(x + side * 0.065, y + 0.035, faceZ);
      parent.add(eye);
      const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.015, 10, 8), iris);
      pupil.scale.z = 0.45;
      pupil.position.set(x + side * 0.065, y + 0.035, faceZ - 0.012);
      parent.add(pupil);
      const ear = new THREE.Mesh(new THREE.SphereGeometry(0.035, 10, 8), skin);
      ear.scale.set(0.55, 1, 0.42);
      ear.position.set(x + side * 0.18, y, z);
      parent.add(ear);
    }

    const nose = new THREE.Mesh(new THREE.ConeGeometry(0.026, 0.075, 10), skin);
    nose.rotation.x = -Math.PI / 2;
    nose.position.set(x, y - 0.005, faceZ - 0.025);
    parent.add(nose);
    const mouth = new THREE.Mesh(new THREE.CapsuleGeometry(0.009, 0.045, 3, 8), lip);
    mouth.rotation.z = Math.PI / 2;
    mouth.position.set(x, y - 0.09, faceZ - 0.005);
    parent.add(mouth);

    if (variant % 4 === 0 || variant % 4 === 2) {
      const frame = new THREE.MeshStandardMaterial({ color: 0x283746, metalness: 0.45, roughness: 0.35 });
      for (const side of [-1, 1]) {
        const rim = new THREE.Mesh(new THREE.TorusGeometry(0.052, 0.008, 6, 16), frame);
        rim.position.set(x + side * 0.065, y + 0.035, faceZ - 0.021);
        parent.add(rim);
      }
      this.addBox(parent, 0.075, 0.009, 0.01, x, y + 0.035, faceZ - 0.025, 0x283746);
    }

    if (variant % 3 === 0) {
      const bob = new THREE.Mesh(new THREE.SphereGeometry(0.21, 18, 12), hair);
      bob.scale.set(1.03, 1.25, 0.82);
      bob.position.set(x, y - 0.015, z + 0.07);
      parent.add(bob);
    } else if (variant % 3 === 1) {
      const fringe = new THREE.Mesh(new THREE.CapsuleGeometry(0.09, 0.14, 3, 10), hair);
      fringe.rotation.z = -0.5;
      fringe.scale.set(0.62, 1, 0.5);
      fringe.position.set(x - 0.055, y + 0.155, z - 0.08);
      parent.add(fringe);
    }

    if (seated) {
      this.addBox(parent, 0.11, 0.08, 0.025, -0.065, 1.245, 0.49, 0xf7f9fb);
      this.addBox(parent, 0.11, 0.08, 0.025, 0.065, 1.245, 0.49, 0xf7f9fb);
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

    this.addBox(this.world, 1.15, 0.18, 0.82, -2.15, 0.18, 0.8, 0x34566f);
    this.addBox(this.world, 0.12, 1.25, 0.12, -2.15, 0.84, 0.48, 0x587b94);
    this.addBox(this.world, 1.65, 0.82, 0.08, -2.15, 1.62, 0.48, 0x173c58, true);
    this.addBox(this.world, 1.4, 0.58, 0.025, -2.15, 1.62, 0.43, 0x2681b5, true);
  }

  private addCorridorPlants(): void {
    const x = this.roomWidth / 2 + this.gapX / 2;
    const z = this.roomDepth / 2 + this.gapZ / 2;
    this.addPlant(-x, -z, 0.8);
    this.addPlant(x, -z, 0.8);
    this.addPlant(-x, z, 0.8);
    this.addPlant(x, z, 0.8);
  }

  private addOfficeDecor(): void {
    if (!this.world) return;
    const plantPositions: [number, number, number][] = [
      [-14.6, -5.2, 0.95], [14.6, -5.2, 0.95],
      [-14.6, 5.2, 0.95], [14.6, 5.2, 0.95],
      [-6.6, -0.7, 0.7], [6.6, -0.7, 0.7],
      [-6.6, 7.6, 0.7], [6.6, 7.6, 0.7]
    ];
    for (const [x, z, scale] of plantPositions) this.addPlant(x, z, scale);
    void this.addRealisticPlant('/models/potted-ficus.glb', -15.3, -8.3, 2.65);
    void this.addRealisticPlant('/models/potted-ficus.glb', 15.3, -8.3, 2.65);
    void this.addRealisticPlant('/models/fiddle-leaf-fig.glb', -14.8, 7.8, 2.5);
    void this.addRealisticPlant('/models/areca-palm.glb', 14.8, 7.8, 2.8);
    void this.addRealisticPlant('/models/fiddle-leaf-fig.glb', -7.0, 11.2, 2.0);
    void this.addRealisticPlant('/models/areca-palm.glb', 7.0, 11.2, 2.25);

    const lounge = new THREE.Group();
    lounge.position.set(-13.8, 0.2, 10.9);
    lounge.rotation.y = Math.PI / 2;
    const upholstery = new THREE.MeshStandardMaterial({ color: 0x73998c, roughness: 0.88 });
    for (const x of [-1.0, 1.0]) {
      const seat = new THREE.Mesh(new RoundedBoxGeometry(1.5, 0.46, 0.82, 5, 0.14), upholstery);
      seat.position.set(x, 0.46, 0);
      seat.castShadow = true;
      lounge.add(seat);
      const back = new THREE.Mesh(new RoundedBoxGeometry(1.5, 0.9, 0.2, 5, 0.12), upholstery);
      back.position.set(x, 0.83, 0.34);
      back.rotation.x = -0.08;
      back.castShadow = true;
      lounge.add(back);
    }
    this.addBox(lounge, 1.35, 0.09, 0.7, 0, 0.4, -1.25, 0xc7a47d);
    this.addBox(lounge, 0.12, 0.42, 0.12, -0.52, 0.18, -1.25, 0x50606b);
    this.addBox(lounge, 0.12, 0.42, 0.12, 0.52, 0.18, -1.25, 0x50606b);
    this.world.add(lounge);
    void this.addNormalizedAsset(
      '/models/modern-gray-sofa.glb',
      this.world,
      new THREE.Vector3(3.7, 1.3, 1.35),
      new THREE.Vector3(-13.8, 0.22, 10.9),
      Math.PI / 2
    ).then(() => { lounge.visible = false; });

    const reception = new THREE.Group();
    reception.position.set(13.4, 0.2, 10.85);
    reception.rotation.y = -Math.PI / 2;
    const counter = new THREE.Mesh(
      new RoundedBoxGeometry(2.7, 1.05, 0.82, 5, 0.12),
      new THREE.MeshStandardMaterial({ color: 0xf3f4ef, roughness: 0.48 })
    );
    counter.position.y = 0.5;
    counter.castShadow = true;
    reception.add(counter);
    this.addBox(reception, 2.5, 0.045, 0.66, 0, 1.05, 0, 0xb58b65);
    this.addBox(reception, 0.75, 0.48, 0.045, 0, 0.92, 0.38, 0x5a9b85);
    this.addBox(reception, 0.62, 0.42, 0.045, 0, 1.38, 0.08, 0x152637);
    this.addBox(reception, 0.55, 0.34, 0.02, 0, 1.39, 0.115, 0x86d7ce, true);
    this.world.add(reception);
    void this.addNormalizedAsset(
      '/models/wooden-office-desk.glb',
      reception,
      new THREE.Vector3(2.6, 1.0, 0.95),
      new THREE.Vector3(0, 0, 0),
      0
    ).then(() => {
      for (const child of reception.children) child.visible = false;
      const asset = reception.children.find(child => child.userData['normalizedAsset'] !== undefined);
      if (asset) asset.visible = true;
    });

    this.addFloorLamp(-8.2, 10.45);
    this.addFloorLamp(8.2, 10.45);
  }

  private addFloorLamp(x: number, z: number): void {
    if (!this.world) return;
    const metal = new THREE.MeshStandardMaterial({ color: 0x3d4e59, metalness: 0.5, roughness: 0.4 });
    const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.035, 0.045, 1.75, 14), metal);
    stem.position.set(x, 1.02, z);
    stem.castShadow = true;
    this.world.add(stem);
    const shade = new THREE.Mesh(
      new THREE.CylinderGeometry(0.24, 0.42, 0.48, 24, 1, true),
      new THREE.MeshStandardMaterial({ color: 0xf3d7a5, emissive: 0xffc86a, emissiveIntensity: 0.18, side: THREE.DoubleSide })
    );
    shade.position.set(x, 1.95, z);
    shade.castShadow = true;
    this.world.add(shade);
    const base = new THREE.Mesh(new THREE.CylinderGeometry(0.28, 0.32, 0.06, 24), metal);
    base.position.set(x, 0.15, z);
    this.world.add(base);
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

  private makeActivityPill(
    title: string,
    subtitle: string,
    accent: number,
    statusLabel: string,
  ): THREE.Sprite {
    const canvas = document.createElement('canvas');
    canvas.width = 720;
    canvas.height = 176;

    const context = canvas.getContext('2d')!;
    context.clearRect(0, 0, canvas.width, canvas.height);

    const left = 8, top = 8, width = 704, height = 160, radius = 24;
    const accentText = '#' + accent.toString(16).padStart(6, '0');
    context.shadowColor = 'rgba(2, 14, 25, 0.38)';
    context.shadowBlur = 18;
    context.shadowOffsetY = 5;
    context.fillStyle = 'rgba(7, 27, 42, 0.98)';
    context.strokeStyle = accentText;
    context.lineWidth = 5;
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
    context.stroke();
    context.shadowColor = 'transparent';
    context.shadowBlur = 0;
    context.shadowOffsetY = 0;

    context.fillStyle = accentText;
    context.fillRect(18, 30, 9, 116);
    context.beginPath();
    context.arc(51, 43, 9, 0, Math.PI * 2);
    context.fill();

    context.textAlign = 'left';
    context.fillStyle = accentText;
    context.font = '800 22px Inter, Arial, sans-serif';
    context.fillText('LIVE · ' + this.truncate(statusLabel, 26).toUpperCase(), 72, 51, 590);

    context.fillStyle = '#f3f9fd';
    context.font = '800 35px Inter, Arial, sans-serif';
    context.fillText(this.truncate(title, 38), 48, 105, 625);

    context.fillStyle = '#9fb7c8';
    context.font = '700 20px Inter, Arial, sans-serif';
    context.fillText(this.truncate(subtitle, 44), 48, 143, 625);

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

  private makeWoodTexture(seed: number): THREE.CanvasTexture {
    const canvas = document.createElement('canvas');
    canvas.width = 512;
    canvas.height = 512;
    const context = canvas.getContext('2d')!;
    const palettes = [
      ['#b88c5c', '#d4b07f', '#9d7047'],
      ['#c49b6c', '#d7b887', '#aa7e51'],
      ['#ad8052', '#caa16d', '#91643f']
    ];
    const colors = palettes[seed % palettes.length];
    context.fillStyle = colors[0];
    context.fillRect(0, 0, 512, 512);
    for (let plank = 0; plank < 8; plank++) {
      const y = plank * 64;
      context.fillStyle = plank % 2 ? colors[1] : colors[0];
      context.fillRect(0, y + 2, 512, 60);
      context.strokeStyle = colors[2];
      context.globalAlpha = 0.42;
      context.lineWidth = 2;
      context.beginPath();
      context.moveTo(0, y + 1);
      context.lineTo(512, y + 1);
      context.stroke();
      for (let grain = 0; grain < 7; grain++) {
        context.globalAlpha = 0.12 + grain * 0.012;
        context.strokeStyle = grain % 2 ? '#70462b' : '#f0d1a2';
        context.lineWidth = 1 + grain % 2;
        context.beginPath();
        context.moveTo(0, y + 8 + grain * 7);
        for (let x = 0; x <= 512; x += 32) {
          context.lineTo(x, y + 8 + grain * 7 + Math.sin((x + seed * 19 + grain * 9) * 0.045) * 3);
        }
        context.stroke();
      }
    }
    context.globalAlpha = 1;
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.wrapS = THREE.RepeatWrapping;
    texture.wrapT = THREE.RepeatWrapping;
    texture.repeat.set(2.6, 2.6);
    texture.anisotropy = this.renderer?.capabilities.getMaxAnisotropy() || 1;
    return texture;
  }

  private makeStoneTexture(): THREE.CanvasTexture {
    const canvas = document.createElement('canvas');
    canvas.width = 256;
    canvas.height = 256;
    const context = canvas.getContext('2d')!;
    context.fillStyle = '#d9dfdc';
    context.fillRect(0, 0, 256, 256);
    for (let i = 0; i < 1700; i++) {
      const alpha = 0.025 + (i % 5) * 0.008;
      context.fillStyle = `rgba(83,101,109,${alpha})`;
      const size = 1 + (i % 3);
      context.fillRect((i * 97) % 256, (i * 43) % 256, size, size);
    }
    context.strokeStyle = 'rgba(105,122,127,.18)';
    context.lineWidth = 2;
    context.beginPath();
    context.moveTo(0, 128);
    context.lineTo(256, 128);
    context.moveTo(128, 0);
    context.lineTo(128, 256);
    context.stroke();
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.wrapS = THREE.RepeatWrapping;
    texture.wrapT = THREE.RepeatWrapping;
    texture.repeat.set(3, 3);
    texture.anisotropy = this.renderer?.capabilities.getMaxAnisotropy() || 1;
    return texture;
  }

  private makeLabelSprite(title: string, subtitle: string, accent: number): THREE.Sprite {
    const canvas = document.createElement('canvas');
    canvas.width = 640;
    canvas.height = 128;

    const context = canvas.getContext('2d')!;
    context.clearRect(0, 0, canvas.width, canvas.height);

    context.fillStyle = 'rgba(255, 255, 255, 0.96)';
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

    context.fillStyle = '#263e52';
    context.font = '800 38px Inter, Arial, sans-serif';
    context.fillText(this.truncate(title, 26), 48, 58, 555);

    context.fillStyle = '#718698';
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
    const targetPosition = target.clone().addScaledVector(direction, 46);
    const camera = this.camera;
    const controls = this.controls;
    const startTarget = controls.target.clone();
    const startPosition = camera.position.clone();
    const startZoom = camera.zoom;
    const startedAt = performance.now();
    const duration = 850;
    const animateCamera = (now: number): void => {
      if (!camera || !controls) return;
      const progress = Math.min(1, (now - startedAt) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      controls.target.lerpVectors(startTarget, target, eased);
      camera.position.lerpVectors(startPosition, targetPosition, eased);
      camera.zoom = startZoom + (2.35 - startZoom) * eased;
      camera.updateProjectionMatrix();
      camera.lookAt(controls.target);
      controls.update();
      if (progress < 1) {
        this.cameraTransitionFrame = requestAnimationFrame(animateCamera);
      }
    };
    cancelAnimationFrame(this.cameraTransitionFrame);
    this.cameraTransitionFrame = requestAnimationFrame(animateCamera);
    this.camera.near = 0.1;
    this.camera.far = 260;
    this.isWideView = false;
  }

  private followCurrentAssignment(): void {
    if (!this.followActiveAgent || this.preferredFollowCode) return;
    const priority: Record<string, number> = { RUNNING: 0, MEETING: 1 };
    const next = [...this.activeAssignments]
      .filter(item => item.status === 'RUNNING' || item.status === 'MEETING')
      .sort((a, b) => (priority[a.status] ?? 2) - (priority[b.status] ?? 2))[0];
    if (!next?.agent_code) return;
    requestAnimationFrame(() => this.focusAgent(next.agent_code));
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

  private resize(): void {
    const host = this.viewport?.nativeElement;
    if (!host || !this.renderer || !this.camera) return;

    const width = Math.max(host.clientWidth, 1);
    const height = Math.max(host.clientHeight, 1);
    this.renderer.setSize(width, height, false);

    if (this.world && !this.hasAutoFitted) {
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
