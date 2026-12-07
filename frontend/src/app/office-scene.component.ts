import { CommonModule } from '@angular/common';
import {
  AfterViewInit, Component, ElementRef, EventEmitter, Input,
  OnChanges, OnDestroy, Output, SimpleChanges, ViewChild
} from '@angular/core';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Agent, Department } from './api.service';

@Component({
  selector: 'avco-office-scene',
  standalone: true,
  imports: [CommonModule],
  template: '<div #viewport class="viewport"></div><div class="scene-error" *ngIf="error">{{ error }}</div>',
  styles: [':host{display:block;position:relative;width:100%;height:100%;min-height:390px}.viewport{position:absolute;inset:0;overflow:hidden}.viewport canvas{display:block;width:100%;height:100%;outline:none}.scene-error{position:absolute;left:14px;right:14px;bottom:14px;padding:10px;border-radius:8px;background:#392b20;color:#ffd6a8;font-size:11px}']
})
export class OfficeSceneComponent implements AfterViewInit, OnChanges, OnDestroy {
  @Input() agents: Agent[] = [];
  @Input() departments: Department[] = [];
  @Input() statuses: Record<string, string> = {};
  @Output() agentSelected = new EventEmitter<Agent>();
  @ViewChild('viewport', { static: true }) viewport!: ElementRef<HTMLDivElement>;

  error = '';
  private scene?: THREE.Scene;
  private camera?: THREE.PerspectiveCamera;
  private renderer?: THREE.WebGLRenderer;
  private controls?: OrbitControls;
  private world?: THREE.Group;
  private observer?: ResizeObserver;
  private frame = 0;
  private readonly agentRoots: THREE.Group[] = [];
  private readonly raycaster = new THREE.Raycaster();
  private readonly pointer = new THREE.Vector2();
  private readonly palette = [0x68a6ff, 0x43d6ba, 0xb69cff, 0xffb86c, 0xff7e9c, 0x80d68b];

  ngAfterViewInit(): void {
    this.initialize();
    this.rebuildOffice();
  }

  ngOnChanges(changes: SimpleChanges): void {
    if (this.renderer && (changes['agents'] || changes['departments'] || changes['statuses'])) {
      this.rebuildOffice();
    }
  }

  ngOnDestroy(): void {
    cancelAnimationFrame(this.frame);
    this.observer?.disconnect();
    this.controls?.dispose();
    if (this.world) {
      this.scene?.remove(this.world);
      this.disposeObject(this.world);
    }
    this.renderer?.dispose();
    this.renderer?.domElement.remove();
  }

  private initialize(): void {
    try {
      const host = this.viewport.nativeElement;
      this.scene = new THREE.Scene();
      this.scene.background = new THREE.Color(0x07111d);

      this.camera = new THREE.PerspectiveCamera(42, 1, 0.1, 100);
      this.camera.position.set(18, 19, 23);
      this.camera.lookAt(0, 0, 0);

      this.renderer = new THREE.WebGLRenderer({
        antialias: true,
        powerPreference: 'high-performance'
      });
      this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
      this.renderer.shadowMap.enabled = true;
      this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      host.appendChild(this.renderer.domElement);

      this.controls = new OrbitControls(this.camera, this.renderer.domElement);
      this.controls.enableDamping = true;
      this.controls.dampingFactor = 0.06;
      this.controls.minDistance = 13;
      this.controls.maxDistance = 34;
      this.controls.maxPolarAngle = Math.PI * 0.48;
      this.controls.target.set(0, 0.1, 0);

      this.scene.add(new THREE.HemisphereLight(0xb9d8ff, 0x172537, 2.0));
      const keyLight = new THREE.DirectionalLight(0xffffff, 2.4);
      keyLight.position.set(8, 18, 10);
      keyLight.castShadow = true;
      keyLight.shadow.mapSize.set(1024, 1024);
      this.scene.add(keyLight);

      const rimLight = new THREE.PointLight(0x397dff, 28, 32);
      rimLight.position.set(-10, 8, -10);
      this.scene.add(rimLight);

      this.addFloor();
      this.observer = new ResizeObserver(() => this.resize());
      this.observer.observe(host);
      this.resize();

      this.renderer.domElement.addEventListener('click', this.onCanvasClick);
      this.renderer.domElement.addEventListener('pointermove', this.onCanvasPointerMove);

      const animate = (): void => {
        this.frame = requestAnimationFrame(animate);
        this.controls?.update();
        if (this.renderer && this.scene && this.camera) {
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

  private readonly onCanvasPointerMove = (event: PointerEvent): void => {
    if (!this.renderer || !this.camera) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    this.pointer.set(
      ((event.clientX - rect.left) / rect.width) * 2 - 1,
      -((event.clientY - rect.top) / rect.height) * 2 + 1
    );
    this.raycaster.setFromCamera(this.pointer, this.camera);
    this.renderer.domElement.style.cursor =
      this.raycaster.intersectObjects(this.agentRoots, true).length > 0 ? 'pointer' : 'grab';
  };

  private addFloor(): void {
    if (!this.scene) return;

    const floor = new THREE.Mesh(
      new THREE.PlaneGeometry(30, 30),
      new THREE.MeshStandardMaterial({ color: 0x101f31, roughness: 0.92 })
    );
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.16;
    floor.receiveShadow = true;
    this.scene.add(floor);

    const base = new THREE.Mesh(
      new THREE.BoxGeometry(30.4, 0.34, 30.4),
      new THREE.MeshStandardMaterial({ color: 0x172b40, roughness: 0.72, metalness: 0.15 })
    );
    base.position.y = -0.38;
    base.receiveShadow = true;
    this.scene.add(base);

    const grid = new THREE.GridHelper(30, 30, 0x35516c, 0x23394f);
    grid.position.y = -0.145;
    this.scene.add(grid);

    const stage = new THREE.Mesh(
      new THREE.CylinderGeometry(2.45, 2.45, 0.24, 64),
      new THREE.MeshStandardMaterial({ color: 0x243c56, roughness: 0.48, metalness: 0.4 })
    );
    stage.position.y = 0.02;
    stage.castShadow = true;
    this.scene.add(stage);

    const table = new THREE.Mesh(
      new THREE.CylinderGeometry(1.25, 1.25, 0.14, 48),
      new THREE.MeshStandardMaterial({ color: 0x6ea9d8, emissive: 0x102b49, roughness: 0.3, metalness: 0.5 })
    );
    table.position.y = 0.22;
    table.castShadow = true;
    this.scene.add(table);

    const core = new THREE.Mesh(
      new THREE.SphereGeometry(0.25, 24, 16),
      new THREE.MeshStandardMaterial({ color: 0x8bdcff, emissive: 0x237cc8, emissiveIntensity: 1.5 })
    );
    core.position.y = 0.48;
    this.scene.add(core);
  }

  private rebuildOffice(): void {
    if (!this.scene || !this.renderer) return;
    if (this.world) {
      this.scene.remove(this.world);
      this.disposeObject(this.world);
    }
    this.world = new THREE.Group();
    this.agentRoots.length = 0;

    const departments = this.departments.length ? this.departments : [
      { code: 'executive', name: 'Executive', agent_count: 8 },
      { code: 'research', name: 'Research', agent_count: 8 },
      { code: 'marketing', name: 'Marketing', agent_count: 8 },
      { code: 'creative', name: 'Creative', agent_count: 8 },
      { code: 'production', name: 'Production', agent_count: 8 },
      { code: 'quality', name: 'Quality', agent_count: 8 }
    ];

    departments.forEach((department, departmentIndex) => {
      const angle = -Math.PI / 2 + (departmentIndex * Math.PI * 2) / departments.length;
      const centerX = Math.cos(angle) * 8.2;
      const centerZ = Math.sin(angle) * 8.2;
      const color = this.palette[departmentIndex % this.palette.length];
      this.addDepartmentZone(centerX, centerZ, color);

      const members = this.agents.filter(agent => agent.department === department.code);
      members.forEach((agent, agentIndex) => {
        const column = agentIndex % 4;
        const row = Math.floor(agentIndex / 4);
        const localX = (column - 1.5) * 0.96;
        const localZ = (row - 0.5) * 1.34;
        this.addAgent(agent, centerX + localX, centerZ + localZ, color);
      });
    });

    this.scene.add(this.world);
  }

  private addDepartmentZone(x: number, z: number, color: number): void {
    if (!this.world) return;
    const platform = new THREE.Mesh(
      new THREE.CylinderGeometry(3.12, 3.22, 0.18, 48),
      new THREE.MeshStandardMaterial({ color: 0x172d43, roughness: 0.54, metalness: 0.24 })
    );
    platform.position.set(x, -0.01, z);
    platform.receiveShadow = true;
    platform.castShadow = true;
    this.world.add(platform);

    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(3.05, 0.055, 10, 64),
      new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.32, metalness: 0.6 })
    );
    ring.rotation.x = Math.PI / 2;
    ring.position.set(x, 0.11, z);
    this.world.add(ring);
  }

  private addAgent(agent: Agent, x: number, z: number, departmentColor: number): void {
    if (!this.world) return;
    const state = this.statuses[agent.code] || 'IDLE';
    const statusColor = state === 'RUNNING' ? 0x50e3a4
      : state === 'ATTENTION' ? 0xff6c78
      : departmentColor;

    const root = new THREE.Group();
    root.position.set(x, 0.12, z);
    root.userData['agent'] = agent;

    const desk = new THREE.Mesh(
      new THREE.BoxGeometry(0.82, 0.13, 0.62),
      new THREE.MeshStandardMaterial({ color: 0x38546e, roughness: 0.5, metalness: 0.35 })
    );
    desk.position.y = 0.46;
    desk.castShadow = true;
    root.add(desk);

    const monitor = new THREE.Mesh(
      new THREE.BoxGeometry(0.42, 0.29, 0.045),
      new THREE.MeshStandardMaterial({ color: 0x0d1828, emissive: statusColor, emissiveIntensity: 0.35 })
    );
    monitor.position.set(0, 0.73, -0.2);
    root.add(monitor);

    const body = new THREE.Mesh(
      new THREE.CapsuleGeometry(0.19, 0.34, 4, 10),
      new THREE.MeshStandardMaterial({
        color: departmentColor,
        emissive: departmentColor,
        emissiveIntensity: state === 'RUNNING' ? 0.35 : 0.08,
        roughness: 0.36
      })
    );
    body.position.set(0, 0.84, 0.32);
    body.castShadow = true;
    body.userData['agent'] = agent;
    root.add(body);

    const head = new THREE.Mesh(
      new THREE.SphereGeometry(0.17, 18, 14),
      new THREE.MeshStandardMaterial({ color: 0xe0c4a4, roughness: 0.72 })
    );
    head.position.set(0, 1.17, 0.31);
    head.castShadow = true;
    head.userData['agent'] = agent;
    root.add(head);

    const statusLight = new THREE.Mesh(
      new THREE.SphereGeometry(0.07, 12, 10),
      new THREE.MeshStandardMaterial({ color: statusColor, emissive: statusColor, emissiveIntensity: 1.4 })
    );
    statusLight.position.set(0.26, 0.75, -0.24);
    root.add(statusLight);

    this.agentRoots.push(root);
    this.world.add(root);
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
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height, false);
  }

  private disposeObject(object: THREE.Object3D): void {
    object.traverse(child => {
      const mesh = child as THREE.Mesh;
      if (!mesh.isMesh) return;
      mesh.geometry.dispose();
      const materials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      materials.forEach(material => material.dispose());
    });
  }
}