import { Component, OnDestroy, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Subject, finalize, switchMap, takeUntil, timer } from 'rxjs';
import { Agent, AgentEvent, ApiService, Department, OperationSnapshot, Project, ProjectTask, Skill, TaskResponse } from './api.service';
import { OfficeSceneComponent } from './office-scene.component';

type View = 'office'|'departments'|'agents'|'skills'|'projects';

@Component({
  selector:'avco-root',
  standalone:true,
  imports:[CommonModule,FormsModule,OfficeSceneComponent],
  templateUrl:'./app.component.html',
  styleUrl:'./app.component.css'
})
export class AppComponent implements OnInit,OnDestroy {
  private readonly destroy$ = new Subject<void>();
  activeView: View = 'office';
  apiAvailable = false;
  isRunning = false;
  isRefreshing = false;
  requestText = '';
  provider = 'auto';
  errorMessage = '';
  lastUpdated = new Date();
  departments: Department[] = [];
  agents: Agent[] = [];
  skills: Skill[] = [];
  projects: Project[] = [];
  events: AgentEvent[] = [];
  statuses: Record<string,string> = {};
  selectedAgent: Agent|null = null;
  focusRequest = 0;
  fitOfficeRequest = 0;
  officeExpanded = false;
  selectedProject: Project|null = null;
  selectedProjectTasks: ProjectTask[] = [];
  selectedProjectExecution: OperationSnapshot|null = null;
  projectLoading = false;
  latestResult: TaskResponse|null = null;
  activeOperation: OperationSnapshot|null = null;
  expandedTaskId: number|null = null;
  showFinalResult = false;
  agentSearch = '';
  skillSearch = '';

  constructor(readonly api: ApiService) {}

  ngOnInit(): void {
    timer(0,10000).pipe(
      switchMap(()=>this.api.getDashboard()),
      takeUntil(this.destroy$)
    ).subscribe({
      next:data=>this.applyDashboard(data),
      error:()=>this.apiAvailable=false
    });

    // Only the small event feed is polled rapidly for live Agent movement.
    timer(0,1500).pipe(
      switchMap(()=>this.api.getEvents()),
      takeUntil(this.destroy$)
    ).subscribe({
      next:events=>this.applyEvents(events)
    });

    // Lightweight execution snapshot: owner, concrete action, handoff and outputs.
    timer(0,1500).pipe(
      switchMap(()=>this.api.getActiveOperation()),
      takeUntil(this.destroy$)
    ).subscribe({
      next:operation=>this.activeOperation=operation?.project ? operation : null
    });
  }

  ngOnDestroy(): void { this.destroy$.next(); this.destroy$.complete(); }

  get activeAgents(): number { return Object.values(this.statuses).filter(s=>s==='RUNNING' || s==='MEETING' || s==='DIRECTING').length; }
  agentName(code:string): string { return this.agents.find(agent=>agent.code===code)?.name || code; }
  currentOperationLabel(): string {
    const stage=this.activeOperation?.current?.stage;
    const labels:Record<string,string>={planning:'Project Manager đang lập kế hoạch',meeting:'Đang họp liên phòng ban',execution:'Agent đang thực thi nhiệm vụ',synthesis:'Project Manager đang tổng hợp và bàn giao'};
    return labels[stage||''] || 'Đang xử lý nhiệm vụ';
  }
  currentOfficeLocation(): string {
    const current=this.activeOperation?.current;
    if(!current) return 'Đang chuyển giao giữa các bước';
    if(current.stage==='meeting') return 'Phòng họp chính · AVCO HQ';
    if(current.stage==='planning' || current.stage==='synthesis') return 'Phòng điều hành · Bàn Project Manager';
    const department=current.department || this.agents.find(a=>a.code===current.agent_code)?.department || '';
    return department ? this.departmentName(department)+' · Workstation' : 'Workstation của Agent';
  }
  meetingSpeakerName(): string {
    const code=this.activeOperation?.meeting?.speaker_code;
    return code ? this.agentName(code) : '';
  }
  openActiveProject(): void {
    const project=this.activeOperation?.project;
    if(project) this.selectProject(project);
  }
  openLatestProject(): void {
    if(!this.latestResult) return;
    this.activeView='office';
    if(this.selectedProject?.id!==this.latestResult.project_id) {
      this.selectedProject={id:this.latestResult.project_id,title:'AVCO Project #'+this.latestResult.project_id,status:this.latestResult.status,created_at:new Date().toISOString()};
      this.selectProject(this.selectedProject);
    }
  }
  toggleFinalResult(): void { this.showFinalResult=!this.showFinalResult; }
  toggleTaskOutput(taskId:number): void { this.expandedTaskId=this.expandedTaskId===taskId ? null : taskId; }
  handoffLabel(task:ProjectTask): string {
    const value=task.handoff_to;
    if(typeof value==='string') return value;
    return value?.agent_name || value?.agent_code || 'Project Manager';
  }
  currentHandoffLabel(): string {
    const value=this.activeOperation?.current?.handoff_to;
    if(typeof value==='string') return value;
    return value?.agent_name || value?.agent_code || 'Project Manager';
  }
  operationProgressPercent(): number {
    const progress=this.activeOperation?.progress;
    if(!progress?.total) return 0;
    return Math.min(100,Math.round(progress.completed/progress.total*100));
  }
  get approvedProjects(): number { return this.projects.filter(p=>p.status==='COMPLETED').length; }
  get latestEvents(): AgentEvent[] {
    const projectId=this.activeOperation?.project?.id || this.selectedProject?.id;
    const visible=projectId
      ? this.events.filter(event=>Number(event.detail?.['project_id'])===projectId)
      : this.events;
    const seenMeetingMilestones=new Set<string>();
    const auditEvents=visible.filter(event=>{
      if(event.event_type!=='MEETING_STARTED' && event.event_type!=='MEETING_ENDED') return true;
      const meetingId=String(event.detail?.['meeting_id'] || event.id);
      const key=event.event_type+':'+meetingId;
      if(seenMeetingMilestones.has(key)) return false;
      seenMeetingMilestones.add(key);
      return true;
    });
    return auditEvents.slice(0,16);
  }
  get filteredAgents(): Agent[] {
    const q=this.agentSearch.trim().toLowerCase();
    return q ? this.agents.filter(a=>[a.name,a.code,a.department,a.role].some(v=>(v||'').toLowerCase().includes(q))) : this.agents;
  }
  get filteredSkills(): Skill[] {
    const q=this.skillSearch.trim().toLowerCase();
    return q ? this.skills.filter(s=>[s.name,s.code,s.category,s.execution].some(v=>(v||'').toLowerCase().includes(q))) : this.skills;
  }

  setView(view: View): void { this.activeView=view; }
  selectAgent(agent: Agent): void { this.selectedAgent=agent; this.activeView='office'; }
  focusSelectedAgent(): void { if (this.selectedAgent) this.focusRequest++; }
  toggleOfficeExpanded(): void {
    this.officeExpanded = !this.officeExpanded;
    this.fitOfficeRequest++;
  }
  selectProject(project: Project): void {
    this.selectedProject=project;
    this.projectLoading=true;
    this.selectedProjectTasks=[];
    this.selectedProjectExecution=null;
    this.api.getProjectExecution(project.id).pipe(finalize(()=>this.projectLoading=false)).subscribe({
      next:snapshot=>{
        this.selectedProjectExecution=snapshot;
        this.selectedProjectTasks=snapshot.tasks || [];
      },
      error:()=>this.errorMessage='Không tải được lịch sử của Project #'+project.id
    });
  }
  submitTask(): void {
    const request=this.requestText.trim();
    if(request.length<5 || this.isRunning || !this.apiAvailable) return;
    this.errorMessage='';
    this.latestResult=null;
    this.isRunning=true;
    this.api.createTask(request,this.provider).pipe(finalize(()=>{
      this.isRunning=false;
      this.refreshNow();
    })).subscribe({
      next:result=>{
        this.latestResult=result;
        this.selectedProject=this.projects.find(p=>p.id===result.project_id) || {
          id:result.project_id,title:request.slice(0,80),status:result.status,created_at:new Date().toISOString()
        };
        this.selectedProjectTasks=result.tasks || [];
        if(this.selectedProject) this.selectProject(this.selectedProject);
        this.requestText='';
      },
      error:(err:{error?:{detail?:string}})=>{
        this.errorMessage=err?.error?.detail || 'Không thể gửi công việc. Kiểm tra API và Ollama.';
      }
    });
  }
  refreshNow(): void {
    this.isRefreshing=true;
    this.api.getDashboard().pipe(finalize(()=>this.isRefreshing=false)).subscribe({
      next:data=>this.applyDashboard(data),
      error:()=>this.apiAvailable=false
    });
  }
  departmentName(code:string): string { return this.departments.find(d=>d.code===code)?.name || code; }
  statusOf(code:string): string { return this.statuses[code] || 'IDLE'; }
  statusLabel(status:string): string {
    const labels:Record<string,string>={RUNNING:'Đang làm',DIRECTING:'Đang điều phối',MEETING:'Đang họp',ATTENTION:'Cần kiểm tra',COMPLETED:'Hoàn thành',FAILED:'Lỗi',INTERRUPTED:'Bị gián đoạn',APPROVED:'Đã duyệt',REVIEW_REQUIRED:'Chờ duyệt'};
    return labels[status] || 'Sẵn sàng';
  }
  eventLabel(event:AgentEvent): string {
    const detail=event.detail || {};
    if(event.event_type==='TASK_STARTED' && detail['stage']==='planning') return 'Project Manager: phân tích yêu cầu và lập kế hoạch';
    if(event.event_type==='PLAN_CREATED') return 'Project Manager: hoàn tất phân công đội ngũ';
    if(event.event_type==='TASK_STARTED') return this.agentName(event.agent_code)+': '+String(detail['title'] || 'bắt đầu công việc');
    if(event.event_type==='TASK_COMPLETED') return this.agentName(event.agent_code)+' hoàn thành: '+String(detail['title'] || 'công việc');
    const labels:Record<string,string>={TASK_FAILED:'Agent gặp lỗi khi thực hiện công việc',PROJECT_FAILED:'Dự án dừng do lỗi thực thi',TASK_INTERRUPTED:'Task bị gián đoạn khi backend dừng',PROJECT_INTERRUPTED:'Dự án bị gián đoạn khi backend dừng',PROJECT_COMPLETED:'Dự án hoàn tất',PROJECT_REVIEW_REQUIRED:'Dự án cần kiểm duyệt',MEETING_STARTED:'Đội ngũ tập trung tại phòng họp',MEETING_SPEAKING:'Agent đang phát biểu',MEETING_CONTRIBUTION:'Agent đã hoàn tất lượt phát biểu',MEETING_ENDED:'Kết thúc cuộc họp',PM_DIRECTING_COMPLETED:'Project Manager kết thúc điều phối'};
    if(event.event_type==='MEETING_SPEAKING') return this.eventOwner(event)+' đang phát biểu';
    if(event.event_type==='MEETING_CONTRIBUTION') return this.eventOwner(event)+' đã hoàn tất lượt phát biểu';
    return labels[event.event_type] || event.event_type;
  }
  eventTime(value:string): string {
    const date=new Date(value);
    if(Number.isNaN(date.getTime())) return '—';
    return new Intl.DateTimeFormat('vi-VN',{
      timeZone:'Asia/Ho_Chi_Minh',
      day:'2-digit',month:'2-digit',year:'numeric',
      hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false
    }).format(date);
  }
  durationLabel(seconds:number|null|undefined): string {
    if(seconds===null || seconds===undefined || !Number.isFinite(seconds)) return 'Chưa có dữ liệu';
    const value=Math.max(0,Math.floor(seconds));
    if(value<60) return value+' giây';
    if(value<3600) return Math.floor(value/60)+' phút '+(value%60)+' giây';
    const hours=Math.floor(value/3600);
    const minutes=Math.floor((value%3600)/60);
    if(hours<24) return hours+' giờ '+minutes+' phút';
    return Math.floor(hours/24)+' ngày '+(hours%24)+' giờ';
  }
  eventOwner(event:AgentEvent): string {
    return event.agent_name || this.agentName(event.agent_code);
  }
  eventLocation(event:AgentEvent): string {
    return event.location || 'Văn phòng AVCO';
  }
  eventDescription(event:AgentEvent): string {
    const detail=event.detail || {};
    const contribution=detail['contribution'];
    if(typeof contribution==='string' && contribution.trim()) return contribution;
    return event.action && event.action!==event.event_type ? event.action : '';
  }
  eventEstimate(event:AgentEvent): number|null {
    const value=event.detail?.['estimated_duration_minutes'];
    return typeof value==='number' && Number.isFinite(value) ? value : null;
  }
  currentDurationLabel(): string {
    return this.durationLabel(this.activeOperation?.current?.duration_seconds);
  }
  activeProjectDurationLabel(): string {
    return this.durationLabel(this.activeOperation?.project?.elapsed_seconds);
  }
  taskEstimatedLabel(task:ProjectTask): string {
    const minutes=task.estimated_duration_minutes;
    return minutes ? 'PM ước tính '+minutes+' phút · không phải deadline' : 'Chưa có ước tính';
  }
  private applyDashboard(data:{apiAvailable:boolean;departments:Department[];agents:Agent[];skills:Skill[];projects:Project[];events:AgentEvent[]}): void {
    this.apiAvailable=data.apiAvailable;
    this.departments=data.departments;
    this.agents=data.agents;
    this.skills=data.skills;
    this.projects=data.projects;
    this.applyEvents(data.events);
    this.lastUpdated=new Date();
  }

  private applyEvents(events: AgentEvent[]): void {
    this.events=events;
    const next:Record<string,string>={};
    for(const event of events) {
      if(next[event.agent_code]) continue;
      if(event.event_type==='PM_DIRECTING_COMPLETED' || event.event_type==='MEETING_ENDED' || event.event_type==='TASK_COMPLETED') next[event.agent_code]='IDLE';
      else if(event.event_type==='MEETING_STARTED' || event.event_type==='MEETING_SPEAKING' || event.event_type==='MEETING_CONTRIBUTION' || event.event_type==='PLAN_CREATED') next[event.agent_code]='MEETING';
      else if(event.event_type==='TASK_STARTED' && event.detail?.['stage']==='planning') next[event.agent_code]='DIRECTING';
      else if(event.event_type==='TASK_STARTED') next[event.agent_code]='RUNNING';
      else if(event.event_type==='TASK_FAILED') next[event.agent_code]='ATTENTION';
    }
    this.statuses=next;
  }
}