import { Component, OnDestroy, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Subject, filter, finalize, forkJoin, of, switchMap, take, takeUntil, timer } from 'rxjs';
import { Agent, AgentEvent, ApiService, CompanyAssignment, CompanyOperations, Department, OperationSnapshot, Project, ProjectTask, Skill, TaskResponse, ToolchainPreflight, WorkspaceFile, WorkspaceListing, WorkflowJob } from './api.service';
import { OfficeSceneComponent } from './office-scene.component';
import { CompanyOperationsPanelComponent } from './company-operations-panel.component';
import { AvcoLanguage, LANGUAGE_OPTIONS, TRANSLATIONS, translateAgentName } from './i18n';

type View = 'office'|'departments'|'agents'|'skills'|'projects';

@Component({
  selector:'avco-root',
  standalone:true,
  imports:[CommonModule,FormsModule,OfficeSceneComponent,CompanyOperationsPanelComponent],
  templateUrl:'./app.component.html',
  styleUrls:['./app.component.css','./office-light.component.css']
})
export class AppComponent implements OnInit,OnDestroy {
  private readonly destroy$ = new Subject<void>();
  activeView: View = 'office';
  apiAvailable = false;
  platform = {mode:'LOCAL_MOCK',currency:'VND',real_charges:false,balance_minor:0};
  language: AvcoLanguage = this.readLanguage();
  readonly languageOptions = LANGUAGE_OPTIONS;
  activeSubmissionCount = 0;
  companyOperations: CompanyOperations = { summary: {active_project_count:0,active_agent_count:0,assigned_agent_count:0,queued_agent_count:0,active_department_count:0,assignment_count:0,total_agent_count:0}, projects: [], assignments: [], generated_at: '' };
  showCompanyOperations = false;
  showTaskComposer = false;
  isResuming = false;
  isRefreshing = false;
  requestText = '';
  inputFiles: File[] = [];
  provider = 'auto';
  apiKey = typeof window === 'undefined'
    ? ''
    : window.localStorage.getItem('avco.apiKey') || '';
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
  selectedProjectWorkspace: WorkspaceListing|null = null;
  workspaceLoading = false;
  workspaceError = '';
  projectLoading = false;
  latestResult: TaskResponse|null = null;
  activeJob: WorkflowJob|null = null;
  toolchainPreflight: ToolchainPreflight|null = null;
  installingToolchains = false;
  followActiveAgent = false;
  preferredFollowCode = '';
  workspaceRail: 'now'|'team'|'handoff'|'outputs' = 'now';
  activeOperation: OperationSnapshot|null = null;
  expandedTaskId: number|null = null;
  showFinalResult = false;
  agentSearch = '';
  skillSearch = '';

  constructor(readonly api: ApiService) {}

  private readLanguage(): AvcoLanguage {
    if (typeof window === 'undefined') return 'vi';
    const value = window.localStorage.getItem('avco.language');
    return value === 'en' || value === 'zh-CN' || value === 'ja' || value === 'vi' ? value : 'vi';
  }

  t(key: string): string {
    return TRANSLATIONS[this.language]?.[key] || TRANSLATIONS.vi[key] || key;
  }

  setLanguage(value: string): void {
    if (value !== 'vi' && value !== 'en' && value !== 'zh-CN' && value !== 'ja') return;
    this.language = value;
    if (typeof window !== 'undefined') window.localStorage.setItem('avco.language', value);
  }
  saveApiKey(value: string): void {
    this.apiKey=value.trim();
    if (typeof window === 'undefined') return;
    if(this.apiKey) window.localStorage.setItem('avco.apiKey',this.apiKey);
    else window.localStorage.removeItem('avco.apiKey');
    this.refreshNow();
  }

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

    // Company-wide many-to-many assignment view across every active project.
    timer(0,1500).pipe(
      switchMap(()=>this.api.getCompanyOperations()),
      takeUntil(this.destroy$)
    ).subscribe({
      next:operations=>this.companyOperations=operations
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

  get isRunning(): boolean { return this.activeSubmissionCount > 0; }
  get activeAgents(): number { return this.companyOperations.summary.active_agent_count; }
  get activeAgentCode(): string {
    return this.activeOperation?.current?.agent_code
      || this.liveAssignments.find(item=>item.status==='RUNNING')?.agent_code
      || this.liveAssignments.find(item=>item.status==='MEETING')?.agent_code
      || '';
  }
  get activeAgent(): Agent|null {
    const code=this.preferredFollowCode || this.activeAgentCode;
    return this.agents.find(item=>item.code===code) || null;
  }
  setFollowMode(enabled: boolean): void {
    this.followActiveAgent=enabled;
    if(enabled) this.preferredFollowCode='';
  }
  followAgent(code: string): void {
    this.followActiveAgent=false;
    this.preferredFollowCode=code;
    this.selectedAgent=this.agents.find(item=>item.code===code) || null;
    this.focusRequest++;
  }
  clearFollowAgent(): void {
    this.preferredFollowCode='';
    this.followActiveAgent=true;
  }
  toggleCompanyOperations(): void { this.showCompanyOperations=!this.showCompanyOperations; }
  get liveAssignments(): CompanyAssignment[] {
    const priority:Record<string,number>={RUNNING:0,MEETING:1,QUEUED:2};
    return [...this.companyOperations.assignments].sort((a,b)=>
      (priority[a.status] ?? 3) - (priority[b.status] ?? 3)
      || (a.project_id-b.project_id)
      || a.agent_name.localeCompare(b.agent_name)
    );
  }
  assignmentLocation(assignment: CompanyAssignment): string {
    if (assignment.status === 'QUEUED') return this.t('waitingLocation');
    if (assignment.status === 'MEETING') return this.t('meetingRoom');
    return this.departmentName(assignment.department) + ' · ' + this.t('workstation');
  }
  assignmentStatusLabel(status: string): string {
    if (status === 'QUEUED') return this.t('queuedStatus');
    if (status === 'MEETING') return this.t('inMeeting');
    return this.t('workingStatus');
  }
  assignmentDuration(assignment: CompanyAssignment): string {
    if (assignment.status === 'QUEUED') return this.t('waitingForTurn');
    return assignment.elapsed_seconds===null ? this.t('inProgress') : this.durationLabel(assignment.elapsed_seconds);
  }
  openAssignmentProject(assignment: CompanyAssignment): void {
    const liveProject=this.companyOperations.projects.find(item=>item.id===assignment.project_id);
    const knownProject=this.projects.find(item=>item.id===assignment.project_id);
    const project:Project=knownProject || {
      id:assignment.project_id,
      title:liveProject?.title || assignment.project_title,
      status:liveProject?.status || 'RUNNING',
      created_at:liveProject?.created_at || new Date().toISOString(),
    };
    this.activeView='office';
    this.followAgent(assignment.agent_code);
    this.selectProject(project);
  }
  get workspaceFiles(): WorkspaceFile[] {
    return (this.selectedProjectWorkspace?.items || []).filter(item=>item.type==='file');
  }
  agentName(code:string): string {
    const raw=this.agents.find(agent=>agent.code===code)?.name || code;
    return translateAgentName(raw,this.language);
  }
  currentOperationLabel(): string {
    const stage=this.activeOperation?.current?.stage;
    const labels:Record<string,string>={planning:this.t('taskPlanning'),meeting:this.t('inMeeting'),execution:this.t('workingStatus'),synthesis:this.t('taskSynthesis')};
    return labels[stage||''] || this.t('executing');
  }
  currentOfficeLocation(): string {
    const current=this.activeOperation?.current;
    if(!current) return this.t('transition');
    if(current.stage==='meeting') return this.t('meetingRoom');
    if(current.stage==='planning' || current.stage==='synthesis') return this.t('operationsRoom');
    const department=current.department || this.agents.find(a=>a.code===current.agent_code)?.department || '';
    return department ? this.departmentName(department)+' · '+this.t('workstation') : this.t('workstation');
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
    return value?.agent_code ? this.agentName(value.agent_code) : this.t('roleProjectManager');
  }
  currentHandoffLabel(): string {
    const value=this.activeOperation?.current?.handoff_to;
    if(typeof value==='string') return value;
    return value?.agent_code ? this.agentName(value.agent_code) : this.t('roleProjectManager');
  }
  operationProgressPercent(): number {
    const progress=this.activeOperation?.progress;
    if(!progress?.total) return 0;
    return Math.min(100,Math.round(progress.completed/progress.total*100));
  }
  get approvedProjects(): number { return this.projects.filter(p=>p.status==='COMPLETED').length; }
  get latestEvents(): AgentEvent[] {
    // The office activity stream is company-wide; Project detail has its own task chain.
    const seenMeetingMilestones=new Set<string>();
    const auditEvents=this.events.filter(event=>{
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

  viewTitle(): string {
    const keys:Record<View,string>={office:'commandCenter',departments:'departments',agents:'agentDirectory',skills:'skillLibrary',projects:'projectControl'};
    return this.t(keys[this.activeView]);
  }

  setView(view: View): void { this.activeView=view; }
  selectAgent(agent: Agent): void { this.selectedAgent=agent; this.activeView='office'; }
  focusSelectedAgent(): void { if (this.selectedAgent) this.focusRequest++; }
  toggleOfficeExpanded(): void {
    this.officeExpanded = !this.officeExpanded;
    this.fitOfficeRequest++;
  }
  resumeSelectedProject(): void {
    const project=this.selectedProject;
    if(!project || this.isResuming) return;
    this.errorMessage='';
    this.isResuming=true;
    this.api.resumeProject(project.id,this.language,this.provider).pipe(finalize(()=>{
      this.isResuming=false;
      this.refreshNow();
    })).subscribe({
      next:result=>{
        this.latestResult=result;
        this.selectedProject={...project,status:result.status};
        this.selectProject(this.selectedProject);
      },
      error:()=>this.errorMessage=this.t('retryError')
    });
  }

  selectProject(project: Project): void {
    this.selectedProject=project;
    this.projectLoading=true;
    this.workspaceLoading=true;
    this.workspaceError='';
    this.selectedProjectTasks=[];
    this.selectedProjectExecution=null;
    this.selectedProjectWorkspace=null;
    this.api.getProjectExecution(project.id).pipe(finalize(()=>this.projectLoading=false)).subscribe({
      next:snapshot=>{
        if(this.selectedProject?.id!==project.id) return;
        this.selectedProjectExecution=snapshot;
        this.selectedProjectTasks=snapshot.tasks || [];
      },
      error:()=>this.errorMessage=this.t('loadError')+' #'+project.id
    });
    this.api.getProjectWorkspace(project.id).pipe(finalize(()=>this.workspaceLoading=false)).subscribe({
      next:workspace=>{
        if(this.selectedProject?.id===project.id) this.selectedProjectWorkspace=workspace;
      },
      error:()=>{
        if(this.selectedProject?.id===project.id) this.workspaceError=this.t('workspaceLoadError');
      }
    });
  }
  submitTask(): void {
    const request=this.requestText.trim();
    if(request.length<5 || !this.apiAvailable) return;
    const selectedProvider=this.provider;
    const selectedLanguage=this.language;
    this.errorMessage='';
    this.activeSubmissionCount++;
    const uploads = this.inputFiles.length
      ? forkJoin(this.inputFiles.map(file=>this.api.uploadInput(file)))
      : of([]);
    uploads.pipe(
      switchMap(inputs=>this.api.submitJob(
        request,
        selectedProvider,
        selectedLanguage,
        inputs.map(input=>input.input_id),
      )),
      switchMap(job=>{
        this.activeJob=job;
        return timer(0,1500).pipe(
          switchMap(()=>this.api.getJob(job.job_id)),
          filter(next=>next.status==='COMPLETED' || next.status==='FAILED' || next.status==='CANCELLED'),
          take(1)
        );
      }),
      finalize(()=>{
        this.activeSubmissionCount=Math.max(0,this.activeSubmissionCount-1);
        this.refreshNow();
      })
    ).subscribe({
      next:job=>{
        this.activeJob=job;
        if(job.status!=='COMPLETED' || !job.result) {
          this.errorMessage=job.error || this.t('sendError');
          return;
        }
        const result=job.result;
        this.latestResult=result;
        const project=this.projects.find(p=>p.id===result.project_id) || {
          id:result.project_id,title:request.slice(0,80),status:result.status,created_at:new Date().toISOString()
        };
        this.selectedProject=project;
        this.selectedProjectTasks=result.tasks || [];
        this.selectProject(project);
        // Do not erase a second request that the user typed while this one ran.
        if(this.requestText.trim()===request) this.requestText='';
        this.inputFiles=[];
        this.showTaskComposer=false;
      },
      error:(err:{error?:{detail?:string | {code?:string;message?:string}}})=>{
        const detail=err?.error?.detail;
        if(detail && typeof detail!=='string' && detail.code==='TOOLCHAIN_CONSENT_REQUIRED') {
          this.api.preflightToolchains(request).subscribe({
            next:preflight=>this.toolchainPreflight=preflight,
            error:()=>this.errorMessage=this.t('sendError')
          });
          return;
        }
        this.errorMessage=typeof detail==='string' ? detail : this.t('sendError');
      }
    });
  }
  resolveToolchains(approved: boolean): void {
    const consent=this.toolchainPreflight?.consent_token;
    if(!consent) {
      this.toolchainPreflight=null;
      return;
    }
    this.installingToolchains=true;
    this.api.consentToolchains(consent,approved,false).pipe(finalize(()=>this.installingToolchains=false)).subscribe({
      next:result=>{
        this.toolchainPreflight=null;
        if(!approved) return;
        this.errorMessage=result.installed
          ? this.t('toolchainsReadyRetry')
          : this.t('toolchainInstallFailed');
      },
      error:()=>this.errorMessage=this.t('toolchainInstallFailed')
    });
  }
  selectInputFiles(event: Event): void {
    const target=event.target as HTMLInputElement;
    this.inputFiles=Array.from(target.files || []).slice(0,20);
  }
  removeInputFile(index: number): void {
    this.inputFiles=this.inputFiles.filter((_,itemIndex)=>itemIndex!==index);
  }
  cancelActiveJob(): void {
    const job=this.activeJob;
    if(!job || job.status==='COMPLETED' || job.status==='FAILED' || job.status==='CANCELLED') return;
    this.api.cancelJob(job.job_id).subscribe({
      next:cancelled=>this.activeJob=cancelled,
      error:(err:{error?:{detail?:string}})=>this.errorMessage=err?.error?.detail || this.t('sendError')
    });
  }
  refreshNow(): void {
    this.isRefreshing=true;
    this.api.getDashboard().pipe(finalize(()=>this.isRefreshing=false)).subscribe({
      next:data=>this.applyDashboard(data),
      error:()=>this.apiAvailable=false
    });
  }
  departmentName(code:string): string {
    const keys:Record<string,string>={executive:'deptExecutive',research:'deptResearch',creative:'deptCreative',marketing:'deptMarketing',production:'deptProduction',quality:'deptQuality'};
    return keys[code] ? this.t(keys[code]) : (this.departments.find(d=>d.code===code)?.name || code);
  }
  taskTitle(task:ProjectTask): string {
    if(task.stage==='planning') return this.t('taskPlanning');
    if(task.stage==='synthesis') return this.t('taskSynthesis');
    return task.title;
  }
  statusOf(code:string): string { return this.statuses[code] || 'IDLE'; }
  statusLabel(status:string): string {
    const labels:Record<string,string>={RUNNING:this.t('workingStatus'),DIRECTING:this.t('directing'),MEETING:this.t('inMeeting'),ATTENTION:this.t('needsCheck'),COMPLETED:this.t('finished'),FAILED:this.t('failed'),INTERRUPTED:this.t('interrupted'),APPROVED:this.t('approvedStatus'),REVIEW_REQUIRED:this.t('waitingApproval')};
    return labels[status] || this.t('ready');
  }
  eventLabel(event:AgentEvent): string {
    const detail=event.detail || {};
    if(event.event_type==='TASK_STARTED' && detail['stage']==='planning') return this.t('eventPlanning');
    if(event.event_type==='PLAN_CREATED') return this.t('eventPlanCreated');
    if(event.event_type==='TASK_STARTED') return this.agentName(event.agent_code)+': '+String(detail['title'] || this.t('eventStarted'));
    if(event.event_type==='TASK_COMPLETED') return this.agentName(event.agent_code)+' '+this.t('eventFinished')+': '+String(detail['title'] || '');
    const labels:Record<string,string>={TASK_FAILED:this.t('eventFailed'),PROJECT_FAILED:this.t('eventProjectFailed'),TASK_INTERRUPTED:this.t('eventTaskInterrupted'),PROJECT_INTERRUPTED:this.t('eventProjectInterrupted'),PROJECT_COMPLETED:this.t('eventProjectCompleted'),PROJECT_REVIEW_REQUIRED:this.t('eventReview'),PROJECT_RESUME_STARTED:this.t('eventResume'),MEETING_STARTED:this.t('eventMeetingStarted'),MEETING_ENDED:this.t('eventMeetingEnded'),PM_DIRECTING_COMPLETED:this.t('eventPlanCreated')};
    if(event.event_type==='MEETING_SPEAKING') return this.eventOwner(event)+' '+this.t('eventSpeaking');
    if(event.event_type==='MEETING_CONTRIBUTION') return this.eventOwner(event)+' '+this.t('eventContribution');
    return labels[event.event_type] || event.event_type;
  }
  eventTime(value:string): string {
    const date=new Date(value);
    if(Number.isNaN(date.getTime())) return '—';
    const locale:Record<AvcoLanguage,string>={vi:'vi-VN',en:'en-US','zh-CN':'zh-CN',ja:'ja-JP'};
    return new Intl.DateTimeFormat(locale[this.language],{
      timeZone:'Asia/Ho_Chi_Minh',
      day:'2-digit',month:'2-digit',year:'numeric',
      hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false
    }).format(date);
  }
  formattedLastUpdated(): string {
    const locale:Record<AvcoLanguage,string>={vi:'vi-VN',en:'en-US','zh-CN':'zh-CN',ja:'ja-JP'};
    return new Intl.DateTimeFormat(locale[this.language],{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false,timeZone:'Asia/Ho_Chi_Minh'}).format(this.lastUpdated);
  }
  durationLabel(seconds:number|null|undefined): string {
    if(seconds===null || seconds===undefined || !Number.isFinite(seconds)) return this.t('noData');
    const value=Math.max(0,Math.floor(seconds));
    if(value<60) return value+' '+this.t('seconds');
    if(value<3600) return Math.floor(value/60)+' '+this.t('minutes')+' '+(value%60)+' '+this.t('seconds');
    const hours=Math.floor(value/3600);
    const minutes=Math.floor((value%3600)/60);
    if(hours<24) return hours+' '+this.t('hours')+' '+minutes+' '+this.t('minutes');
    return Math.floor(hours/24)+' '+this.t('days')+' '+(hours%24)+' '+this.t('hours');
  }
  eventOwner(event:AgentEvent): string {
    return this.agentName(event.agent_code);
  }
  eventLocation(event:AgentEvent): string {
    const location=event.location || '';
    if(location.includes('Phòng họp')) return this.t('meetingRoom');
    if(location.includes('Phòng điều hành')) return this.t('operationsRoom');
    return this.t('officeLocation');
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
    return minutes ? this.t('estimate')+' '+minutes+' '+this.t('minutes')+' · '+this.t('notDeadline') : this.t('noEstimate');
  }
  private applyDashboard(data:{apiAvailable:boolean;departments:Department[];agents:Agent[];skills:Skill[];projects:Project[];events:AgentEvent[];platform?:{mode:string;currency:string;real_charges:boolean;balance_minor:number}}): void {
    this.apiAvailable=data.apiAvailable;
    this.departments=data.departments;
    this.agents=data.agents;
    this.skills=data.skills;
    this.projects=data.projects;
    if(data.platform) this.platform=data.platform;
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