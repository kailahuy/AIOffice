import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, catchError, forkJoin, map, of } from 'rxjs';

export interface Department { code: string; name: string; agent_count: number; }
export interface Agent { code: string; name: string; department: string; role: string; skills: string[]; }
export interface Skill { code: string; name: string; category: string; version: string; execution: string; }
export interface Project { id: number; title: string; status: string; created_at: string; }
export interface AgentEvent {
  id: number; agent_code: string; agent_name?: string; event_type: string;
  detail: Record<string, unknown>; action?: string; location?: string;
  duration_seconds?: number | null; created_at: string;
}
export interface ProjectTask {
  id: number; title: string; description: string; department: string;
  agent_code: string; status: string; result: string | null; created_at: string;
  stage?: string; skill?: string; action?: string; input_summary?: string;
  expected_output?: string; handoff_to?: string | {agent_code:string;agent_name:string;department:string};
  step_number?: number; total_steps?: number; estimated_duration_minutes?: number | null;
  provider?: string; started_at?: string | null; ended_at?: string | null; duration_seconds?: number | null;
}
export interface ExecutionCurrent {
  id?: number; task_id?: number; agent_code: string; agent_name?: string; title?: string;
  task_title?: string; stage: string; action: string; status: string;
  input_summary?: string; expected_output?: string; handoff_to?: string | {agent_code:string;agent_name:string;department:string};
  step_number?: number; total_steps?: number; department?: string;
  estimated_duration_minutes?: number | null; started_at?: string | null; duration_seconds?: number | null;
}
export interface OperationSnapshot {
  project: (Project & {request?: string;started_at?:string;ended_at?:string|null;elapsed_seconds?:number;duration_seconds?:number}) | null;
  tasks: ProjectTask[];
  events: AgentEvent[];
  current: ExecutionCurrent | null;
  meeting?: {
    active:boolean; meeting_id?:string; room_id?:string;
    participants?:Array<{agent_code:string;name:string;department:string;seat_index?:number}>;
    agenda?:string[]; speaker_code?:string|null; turn_number?:number;
    status?:string; minutes?:string|null; started_at?:string|null; ended_at?:string|null; duration_seconds?:number|null;
    contributions?:Array<{agent_code:string;agent_name:string;department:string;contribution:string;seat_index:number}>;
  } | null;
  quality_gate?: {approved:boolean;status:string;blocking_issues:string[]} | null;
  failure?: {reason:string;exception_type:string;completed_task_count:number} | null;
  video_available?: boolean;
  video_url?: string | null;
  final_output?: {task_id:number;title:string;agent_code:string;result:string} | null;
  report_url?: string;
  timeline?: {started_at:string;ended_at:string|null;duration_seconds:number;time_basis:string};
  progress: {completed:number;total:number;outputs:number};
}
export interface TaskResponse {
  project_id: number; status: string; assigned_agent: string; agent_code: string;
  department: string; skill: string; provider: string; result: string;
  task_count: number; tasks: ProjectTask[];
  quality_gate: { approved: boolean; status: string; blocking_issues: string[] };
  team_meeting?: { meeting_id: string; status: string; minutes: string; participants: Array<{agent_code:string;name:string;department:string}> } | null;
  video_artifact?: { status?: string; url?: string; filename?: string } | null;
}
export interface CompanyAssignment {
  assignment_id: string; project_id: number; project_title: string; task_id: number | null;
  agent_code: string; agent_name: string; department: string; task_title: string;
  action: string; stage: string; status: string; started_at: string | null;
  elapsed_seconds: number | null; location: string;
}
export interface CompanyDepartmentAssignments {
  code: string; assignment_count: number;
  agents: Array<{agent_code:string;agent_name:string}>;
  assignments: CompanyAssignment[];
}
export interface CompanyProjectOperations {
  id: number; title: string; status: string; created_at: string;
  active_agent_count: number; assigned_agent_count: number; queued_agent_count: number;
  active_department_count: number; assignment_count: number;
  departments: CompanyDepartmentAssignments[]; assignments: CompanyAssignment[];
}
export interface CompanyOperations {
  summary: {active_project_count:number;active_agent_count:number;assigned_agent_count:number;queued_agent_count:number;active_department_count:number;assignment_count:number;total_agent_count:number};
  projects: CompanyProjectOperations[]; assignments: CompanyAssignment[]; generated_at: string;
}

export interface WorkspaceFile { path: string; type: 'file' | 'directory'; size_bytes?: number; }
export interface WorkspaceListing { directory: string; items: WorkspaceFile[]; count: number; truncated?: boolean; }

export interface DashboardData {
  apiAvailable: boolean; departments: Department[]; agents: Agent[];
  skills: Skill[]; projects: Project[]; events: AgentEvent[];
}

@Injectable({ providedIn: 'root' })
export class ApiService {
  // Reuse the hostname that served the Angular app. This works both for
  // localhost on the Mac and for the Mac's LAN IP from another device.
  readonly baseUrl = `http://${window.location.hostname || '127.0.0.1'}:8000`;

  constructor(private readonly http: HttpClient) {}

  getDashboard(): Observable<DashboardData> {
    return forkJoin({
      health: this.safe(this.http.get<{status: string}>(this.baseUrl + '/health'), {status: 'offline'}),
      departments: this.safe(this.http.get<Department[]>(this.baseUrl + '/api/departments'), []),
      agents: this.safe(this.http.get<Agent[]>(this.baseUrl + '/api/agents'), []),
      skills: this.safe(this.http.get<{total: number; items: Skill[]}>(this.baseUrl + '/api/skills'), {total: 0, items: []}),
      projects: this.safe(this.http.get<Project[]>(this.baseUrl + '/api/projects'), []),
      events: this.safe(this.http.get<AgentEvent[]>(this.baseUrl + '/api/events'), [])
    }).pipe(map(data => ({
      apiAvailable: data.health.status === 'ok',
      departments: data.departments,
      agents: data.agents,
      skills: data.skills.items,
      projects: data.projects,
      events: data.events
    })));
  }

  getEvents(): Observable<AgentEvent[]> {
    return this.safe(this.http.get<AgentEvent[]>(this.baseUrl + '/api/events'), []);
  }

  getActiveOperation(): Observable<OperationSnapshot> {
    return this.safe(this.http.get<OperationSnapshot>(this.baseUrl + '/api/operations/active'), {
      project: null, tasks: [], events: [], current: null,
      progress: {completed: 0, total: 0, outputs: 0}
    });
  }

  getCompanyOperations(): Observable<CompanyOperations> {
    return this.safe(this.http.get<CompanyOperations>(this.baseUrl + '/api/operations/company'), {
      summary: {active_project_count:0,active_agent_count:0,assigned_agent_count:0,queued_agent_count:0,active_department_count:0,assignment_count:0,total_agent_count:0},
      projects: [], assignments: [], generated_at: new Date().toISOString()
    });
  }

  getProjectExecution(id: number): Observable<OperationSnapshot> {
    return this.http.get<OperationSnapshot>(this.baseUrl + '/api/projects/' + id + '/execution');
  }

  createTask(request: string, provider: string, language: string = 'vi'): Observable<TaskResponse> {
    return this.http.post<TaskResponse>(this.baseUrl + '/api/tasks', {
      request, title: request.slice(0, 80), provider, language
    });
  }

  resumeProject(id: number, language: string = 'vi', provider: string = 'auto'): Observable<TaskResponse> {
    const params = `?language=${encodeURIComponent(language)}&provider=${encodeURIComponent(provider)}`;
    return this.http.post<TaskResponse>(this.baseUrl + '/api/projects/' + id + '/resume' + params, {});
  }

  getProjectTasks(id: number): Observable<ProjectTask[]> {
    return this.http.get<ProjectTask[]>(this.baseUrl + '/api/projects/' + id + '/tasks');
  }

  getProjectWorkspace(id: number): Observable<WorkspaceListing> {
    return this.http.get<WorkspaceListing>(this.baseUrl + '/api/projects/' + id + '/workspace');
  }

  workspaceArchiveUrl(id: number): string {
    return this.baseUrl + '/api/projects/' + id + '/workspace/archive';
  }

  workspaceFileUrl(id: number, path: string): string {
    return this.baseUrl + '/api/projects/' + id + '/workspace/file?path=' + encodeURIComponent(path);
  }

  videoUrl(id: number): string { return this.baseUrl + '/api/projects/' + id + '/video'; }
  reportUrl(id: number): string { return this.baseUrl + '/api/projects/' + id + '/report.md'; }

  private safe<T>(request: Observable<T>, fallback: T): Observable<T> {
    return request.pipe(catchError(() => of(fallback)));
  }
}
