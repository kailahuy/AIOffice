import { CommonModule } from '@angular/common';
import { Component, EventEmitter, Input, Output } from '@angular/core';
import { Agent, CompanyAssignment, CompanyOperations } from './api.service';
import { AvcoLanguage, TRANSLATIONS, translateAgentName } from './i18n';

@Component({
  selector: 'avco-company-operations-panel',
  standalone: true,
  imports: [CommonModule],
  template: `
    <section class="company-ops-panel">
      <div class="company-ops-heading">
        <div><small>{{ t('companyOperations') }}</small><h3>{{ t('activeAssignments') }}</h3></div>
        <button type="button" class="company-ops-close" (click)="closed.emit()">×</button>
      </div>
      <div class="company-ops-summary">
        <div><b>{{ operations.summary.active_project_count }}</b><small>{{ t('activeProjects') }}</small></div>
        <div><b>{{ operations.summary.assigned_agent_count }}</b><small>{{ t('assignedEmployees') }}</small></div>
        <div><b>{{ operations.summary.active_agent_count }}</b><small>{{ t('activeEmployees') }}</small></div>
        <div><b>{{ operations.summary.active_department_count }}</b><small>{{ t('activeDepartments') }}</small></div>
        <div><b>{{ operations.summary.assignment_count }}</b><small>{{ t('activeAssignments') }}</small></div>
      </div>
      <div class="company-ops-empty" *ngIf="!operations.projects.length">{{ t('noActiveOperations') }}</div>
      <div class="company-ops-project" *ngFor="let project of operations.projects">
        <div class="company-project-heading">
          <div>
            <b>#{{ project.id }} · {{ project.title }}</b>
            <small>{{ project.assigned_agent_count }} {{ t('projectAgents') }} {{ t('projectAssigned') }} · {{ project.active_agent_count }} {{ t('projectCurrentlyWorking') }} · {{ project.queued_agent_count }} {{ t('waitingForTurn') }} · {{ project.active_department_count }} {{ t('departmentCountShort') }}</small>
          </div>
          <span>{{ t('liveTag') }}</span>
        </div>
        <div class="company-project-department" *ngFor="let department of project.departments">
          <div class="company-department-heading"><b>{{ departmentName(department.code) }}</b><span>{{ department.assignment_count }} {{ t('activeAssignments') }}</span></div>
          <div class="company-assignment-row" *ngFor="let assignment of department.assignments">
            <span class="company-assignment-avatar">{{ agentName(assignment.agent_code).slice(0,1) }}</span>
            <div class="company-assignment-info">
              <b>{{ agentName(assignment.agent_code) }} <small>{{ assignment.agent_code }}</small></b>
              <span>{{ assignment.task_title }}</span>
              <em>{{ assignment.action }} · {{ assignmentLocation(assignment) }}</em>
            </div>
            <span class="company-assignment-state" [attr.data-status]="assignment.status">{{ assignmentStatus(assignment) }}</span>
          </div>
        </div>
      </div>
      <p class="company-ops-footnote">{{ t('liveAssignmentHelp') }}</p>
    </section>
  `,
  styles: [`
    :host{display:block}
    .company-ops-panel{position:relative;z-index:12;margin:12px 0 17px;padding:13px;border:1px solid #2b4862;border-radius:12px;background:linear-gradient(145deg,#102337,#0b1725);box-shadow:0 16px 38px #0005}
    .company-ops-heading{display:flex;align-items:center;justify-content:space-between;gap:10px}
    .company-ops-heading small{display:block;color:#7fa2be;font-size:8px;font-weight:850;letter-spacing:1px}
    .company-ops-heading h3{margin:5px 0 0;color:#e2f1fc;font-size:13px}
    .company-ops-close{width:26px;height:26px;border:1px solid #34516a;border-radius:6px;background:#142a3d;color:#cfe5f6;font-size:17px;cursor:pointer}
    .company-ops-summary{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:8px;margin:11px 0}
    .company-ops-summary>div{padding:8px 10px;border:1px solid #213c52;border-radius:8px;background:#0c1b2a}
    .company-ops-summary b,.company-ops-summary small{display:block}
    .company-ops-summary b{color:#e2f1fb;font-size:19px}
    .company-ops-summary small{margin-top:3px;color:#7895ae;font-size:7px;font-weight:800;letter-spacing:.5px}
    .company-ops-empty{padding:18px;text-align:center;color:#91a9bd;font-size:10px}
    .company-ops-project{margin-top:9px;padding:10px;border:1px solid #213b51;border-radius:9px;background:#0b1927}
    .company-project-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;padding-bottom:8px;border-bottom:1px solid #1c3347}
    .company-project-heading>div{min-width:0;flex:1}
    .company-project-heading b,.company-project-heading small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .company-project-heading b{color:#d4e7f6;font-size:10px}
    .company-project-heading small{margin-top:4px;color:#7995ad;font-size:8px}
    .company-project-heading>span{padding:4px 7px;border-radius:5px;background:#15372f;color:#8be0b9;font-size:7px;font-weight:850}
    .company-project-department{margin-top:9px}
    .company-department-heading{display:flex;justify-content:space-between;gap:8px;color:#85a8c4;font-size:8px}
    .company-department-heading b{color:#b5cde0}
    .company-department-heading span{color:#6e8ba5}
    .company-assignment-row{display:flex;align-items:center;gap:8px;margin-top:6px;padding:7px 8px;border:1px solid #1e354a;border-radius:7px;background:#0e2030}
    .company-assignment-avatar{width:24px;height:24px;flex:0 0 24px;display:grid;place-items:center;border-radius:7px;background:#244966;color:#e2f2ff;font-size:9px;font-weight:850}
    .company-assignment-info{min-width:0;flex:1}
    .company-assignment-info>b,.company-assignment-info>span,.company-assignment-info>em{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    .company-assignment-info>b{color:#d8e9f6;font-size:9px}
    .company-assignment-info>b small{margin-left:5px;color:#6686a0;font-size:7px;font-weight:500}
    .company-assignment-info>span{margin-top:3px;color:#a9c3d8;font-size:8px}
    .company-assignment-info>em{margin-top:3px;color:#7895ad;font-size:7px;font-style:normal}
    .company-assignment-state{padding:4px 6px;border-radius:5px;background:#163a31;color:#83dcb8;font-size:7px;font-weight:800;white-space:nowrap}
    .company-assignment-state[data-status='MEETING']{background:#302a4e;color:#c7b7ff}
    .company-assignment-state[data-status='QUEUED']{background:#3a321d;color:#e7cc83}
    .company-ops-footnote{margin:10px 2px 0;color:#718ca4;font-size:8px;line-height:1.5}
    @media(max-width:650px){.company-ops-summary{grid-template-columns:repeat(2,minmax(0,1fr))}.company-assignment-row{align-items:flex-start}.company-assignment-state{margin-left:auto}}
  `]
})
export class CompanyOperationsPanelComponent {
  @Input() operations: CompanyOperations = {
    summary: {active_project_count:0,active_agent_count:0,assigned_agent_count:0,queued_agent_count:0,active_department_count:0,assignment_count:0,total_agent_count:0},
    projects: [], assignments: [], generated_at: ''
  };
  @Input() agents: Agent[] = [];
  @Input() language: AvcoLanguage = 'vi';
  @Output() closed = new EventEmitter<void>();

  t(key: string): string {
    return TRANSLATIONS[this.language]?.[key] || TRANSLATIONS.vi[key] || key;
  }

  agentName(code: string): string {
    const name = this.agents.find(agent => agent.code === code)?.name || code;
    return translateAgentName(name, this.language);
  }

  departmentName(code: string): string {
    const keys: Record<string,string> = {executive:'deptExecutive',research:'deptResearch',creative:'deptCreative',marketing:'deptMarketing',production:'deptProduction',quality:'deptQuality'};
    return keys[code] ? this.t(keys[code]) : code;
  }

  assignmentLocation(assignment: CompanyAssignment): string {
    if (assignment.status === 'QUEUED') return this.t('waitingLocation');
    if (assignment.status === 'MEETING') return this.t('meetingRoom');
    return this.departmentName(assignment.department) + ' · ' + this.t('workstation');
  }

  assignmentStatus(assignment: CompanyAssignment): string {
    if (assignment.status === 'MEETING') return this.t('inMeeting');
    if (assignment.status === 'RUNNING') return this.t('assignmentDoing');
    return this.t('waitingForTurn');
  }
}