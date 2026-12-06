
import json

from app.config import settings
from app.core.agent_runtime import AgentRuntime
from app.core.skill_engine import SkillEngine


class Orchestrator:

    def __init__(self, model_router):
        self.models = model_router
        self.agents = AgentRuntime()
        self.skills = SkillEngine()

    async def run_single_task(self, request: str, provider: str = "auto"):
        """Keep the original single-agent execution for backward compatibility."""
        agent = self.agents.choose(request)

        skill_codes = agent.get("skills", [])
        selected_skill = skill_codes[0] if skill_codes else "task_decomposition"

        result, used_provider = await self.skills.execute(
            selected_skill,
            {
                "task": request,
                "agent": agent["name"],
                "department": agent["department"],
                "expected_output": (
                    "objective, approach, deliverable, risks, next steps"
                )
            },
            self.models,
            provider=provider,
            system=agent["system_prompt"]
        )

        return agent, result, used_provider, selected_skill

    def _fallback_plan(self, request: str, max_steps: int):
        """
        Deterministic fallback when the Project Manager cannot
        return a valid JSON plan.
        """
        text = request.lower()

        advertising_terms = [
            "quảng cáo",
            "advertising",
            "advertisement",
            "campaign",
            "chiến dịch"
        ]

        if any(term in text for term in advertising_terms):
            fallback = [
                {
                    "agent_code": "research_01",
                    "skill_code": "web_research_brief",
                    "title": "Nghiên cứu thị trường",
                    "instruction": (
                        "Phân tích khách hàng mục tiêu, thị trường, "
                        "nhu cầu và các giả định cần kiểm chứng."
                    )
                },
                {
                    "agent_code": "marketing_01",
                    "skill_code": "marketing_strategy",
                    "title": "Xây dựng chiến lược marketing",
                    "instruction": (
                        "Xây dựng thông điệp, định vị sản phẩm, "
                        "đối tượng khách hàng và chiến lược quảng cáo."
                    )
                },
                {
                    "agent_code": "creative_01",
                    "skill_code": "ad_copy",
                    "title": "Sáng tạo nội dung quảng cáo",
                    "instruction": (
                        "Phát triển concept, thông điệp, lời thoại "
                        "và kịch bản quảng cáo."
                    )
                },
                {
                    "agent_code": "production_05",
                    "skill_code": "video_timeline",
                    "title": "Lập kế hoạch sản xuất video",
                    "instruction": (
                        "Xây dựng timeline, phân cảnh, hình ảnh, "
                        "lời đọc và hướng dẫn dựng video."
                    )
                },
                {
                    "agent_code": "quality_01",
                    "skill_code": "content_review",
                    "title": "Kiểm duyệt sản phẩm",
                    "instruction": (
                        "Kiểm tra tính nhất quán, chất lượng nội dung, "
                        "thông điệp và các rủi ro."
                    )
                }
            ]

            return fallback[:max_steps]

        # Generic fallback: delegate to the best matching Agent.
        agent = self.agents.choose(request)
        skill_codes = agent.get("skills", [])

        return [{
            "agent_code": agent["code"],
            "skill_code": (
                skill_codes[0] if skill_codes else "task_decomposition"
            ),
            "title": f"Xử lý yêu cầu: {agent['name']}",
            "instruction": request
        }]

    def _parse_plan(self, raw_plan: str, max_steps: int):
        """Parse and validate the Project Manager's JSON plan."""

        try:
            start = raw_plan.find("{")
            end = raw_plan.rfind("}")

            if start < 0 or end <= start:
                return []

            data = json.loads(raw_plan[start:end + 1])

        except (ValueError, TypeError, AttributeError):
            return []

        raw_tasks = data.get("tasks", [])

        if not isinstance(raw_tasks, list):
            return []

        valid_tasks = []
        used_agents = set()

        for item in raw_tasks:
            if not isinstance(item, dict):
                continue

            agent_code = item.get("agent_code")
            skill_code = item.get("skill_code")

            if not isinstance(agent_code, str):
                continue

            if not isinstance(skill_code, str):
                continue

            if agent_code in used_agents:
                continue

            try:
                agent = self.agents.get(agent_code)
            except KeyError:
                continue

            # A task can only use a Skill assigned to that Agent.
            if skill_code not in agent.get("skills", []):
                continue

            title = item.get("title", "")
            instruction = item.get("instruction", "")

            if not isinstance(instruction, str) or not instruction.strip():
                continue

            if not isinstance(title, str):
                title = ""

            valid_tasks.append({
                "agent_code": agent_code,
                "skill_code": skill_code,
                "title": title.strip() or agent["name"],
                "instruction": instruction.strip()[:4000]
            })

            used_agents.add(agent_code)

            if len(valid_tasks) >= max_steps:
                break

        return valid_tasks

    async def run_multi_agent(
        self,
        request: str,
        provider: str = "auto",
        on_task_event=None
    ):
        """
        Project Manager creates a plan.
        Specialist Agents execute tasks sequentially.
        Project Manager consolidates the final result.
        """

        max_steps = max(1, int(settings.max_agent_steps))

        project_manager = self.agents.get("executive_03")

        # 1. Prepare the list of Agents and their permitted Skills.
        allowed_agents = []

        for agent in self.agents.list():
            if agent.get("role") in ("project_manager", "ai_ceo"):
                continue

            allowed_agents.append({
                "code": agent["code"],
                "name": agent["name"],
                "department": agent["department"],
                "role": agent.get("role", ""),
                "skills": agent.get("skills", [])
            })

        planning_system = (
            project_manager["system_prompt"]
            + "\nYou are the AVCO Project Manager. "
            + "Create an executable task plan using only the supplied Agents "
            + "and their permitted Skills. Return valid JSON only."
        )

        planning_input = {
            "user_request": request,
            "max_agent_steps": max_steps,
            "allowed_agents": allowed_agents,
            "required_output": {
                "tasks": [
                    {
                        "agent_code": "an existing Agent code",
                        "skill_code": "a Skill assigned to that Agent",
                        "title": "short task title",
                        "instruction": "specific instructions for this Agent"
                    }
                ]
            },
            "rules": [
                "Return JSON only. Do not use Markdown.",
                "Use between 1 and max_agent_steps tasks.",
                "Never invent Agent codes or Skill codes.",
                "Choose Agents whose departments match the work.",
                "Put tasks in dependency order.",
                "Pass research and previous results to later Agents.",
                "Include Quality review for public-facing deliverables."
            ]
        }

        raw_plan, planning_provider = await self.skills.execute(
            "task_decomposition",
            planning_input,
            self.models,
            provider=provider,
            system=planning_system
        )

        # 2. Validate the plan. Use a deterministic fallback if invalid.
        plan = self._parse_plan(raw_plan, max_steps)
        plan_source = "project_manager"

        if not plan:
            plan = self._fallback_plan(request, max_steps)
            plan_source = "fallback"

        # 3. Save the planning step in the execution result.
        task_results = [{
            "agent": project_manager,
            "skill": "task_decomposition",
            "title": "Lập kế hoạch và phân công",
            "description": request,
            "result": json.dumps(
                {"tasks": plan},
                ensure_ascii=False,
                indent=2
            ),
            "provider": planning_provider,
            "stage": "planning"
        }]

        if on_task_event:
            on_task_event("completed", task_results[-1])

        specialist_results = []
        used_providers = [planning_provider]

        # 4. Execute specialist tasks sequentially.
        for step_number, step in enumerate(plan, start=1):
            agent = self.agents.get(step["agent_code"])
            skill_code = step["skill_code"]

            previous_results = []

            for previous in specialist_results:
                previous_results.append({
                    "agent": previous["agent"]["name"],
                    "task": previous["title"],
                    "result": previous["result"][-6000:]
                })

            task_input = {
                "original_request": request,
                "task_number": step_number,
                "assigned_task": step["title"],
                "instructions": step["instruction"],
                "previous_agent_results": previous_results,
                "expected_output": (
                    "practical deliverable, assumptions, risks, "
                    "and recommendations"
                )
            }

            task_record = {
                "agent": agent,
                "skill": skill_code,
                "title": step["title"],
                "description": step["instruction"],
                "result": None,
                "provider": provider,
                "stage": "execution"
            }

            if on_task_event:
                on_task_event("started", task_record)

            result, used_provider = await self.skills.execute(
                skill_code,
                task_input,
                self.models,
                provider=provider,
                system=agent["system_prompt"]
            )

            used_providers.append(used_provider)
            task_record["result"] = result
            task_record["provider"] = used_provider

            specialist_results.append(task_record)
            task_results.append(task_record)

            if on_task_event:
                on_task_event("completed", task_record)

        # 5. Project Manager consolidates all specialist deliverables.
        synthesis_input = {
            "original_request": request,
            "execution_plan": plan,
            "specialist_deliverables": [
                {
                    "agent": item["agent"]["name"],
                    "department": item["agent"]["department"],
                    "task": item["title"],
                    "skill": item["skill"],
                    "result": item["result"][-6000:]
                }
                for item in specialist_results
            ],
            "instructions": [
                "Consolidate the specialist deliverables.",
                "Identify missing information and conflicting assumptions.",
                "Do not invent facts or claim external actions were completed.",
                "Provide one coherent final deliverable."
            ]
        }

        synthesis_prompt = (
            "Consolidate the AVCO project results below.\n\n"
            + json.dumps(synthesis_input, ensure_ascii=False, indent=2)
        )

        final_result, synthesis_provider = await self.models.generate(
            synthesis_prompt,
            provider=provider,
            system=project_manager["system_prompt"]
        )

        used_providers.append(synthesis_provider)

        unique_providers = list(dict.fromkeys(used_providers))
        provider_summary = (
            unique_providers[0]
            if len(unique_providers) == 1
            else "mixed"
        )

        return {
            "agent": project_manager,
            "skill": "task_decomposition",
            "provider": provider_summary,
            "result": final_result,
            "tasks": task_results,
            "plan": plan,
            "plan_source": plan_source
        }
