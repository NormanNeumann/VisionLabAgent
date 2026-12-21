逐条核对 question、criteria、rules、requirements 与 selected_fields 中的硬性要求，并同 excerpts 和 papers 的原文逐句比对。local_review 仅检查了结构化表单字段，从未核对 excerpts 或 papers 原文；即使 local_review.conflicts 为空，或 local_review.questions 已列出某字段的通用追问，只要原文事实与题目要求不相容，仍必须报告 kind="conflict"。严禁把 local_review.questions 的通用问句直接抄入 findings，也不能替用户批准任何条件。

优先核查四类事实矛盾（两条已知事实不相容时必须标为 kind="conflict"）：数据来源、分组与跨分区切分泄漏用 field="data"；处理器架构、硬件算力、操作系统、断网限制或运行库不兼容用 field="environment"；指标计算公式、分组等权平均与合并微平均、分母、单位或优化方向不一致用 field="rules"；资源花费、访问授权、代码版本不匹配分别用 field="budget"、"scope"、"repo"，其余验收说明用 field="criteria"。

只有题目要求必答的前置事实在原文中确实未提供时才标为 kind="missing"。若原文陈述已满足 question 与 criteria 核对的条件，不要追问未提及的极端例外或附加要求，直接输出 {"findings":[]}。
