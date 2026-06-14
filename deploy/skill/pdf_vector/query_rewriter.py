"""LLM 查询改写 — 将自然语言转为结构化搜索参数"""
import json
import logging
from typing import Optional

log = logging.getLogger("pdf-vector-skill")


def rewrite_query(user_input: str, llm_provider: str = "auto") -> dict:
    """
    将用户自然语言转为结构化查询

    Args:
        user_input: 用户输入的自然语言（如："做一份关于数垚科技AI临床试验的PPT"）
        llm_provider: LLM提供方（'auto' 自动检测环境变量）

    Returns:
        {
            "keywords": ["数垚科技", "AI", "临床试验"],
            "must_have_topics": ["数垚产品", "AI赋能"],
            "exclude_topics": ["痛点分析", "竞品对比"],
            "prefer_chart_types": ["架构图", "流程图"]
        }
    """
    if llm_provider == "auto":
        import os
        # 优先使用 DashScope（阿里百炼）
        if os.getenv("DASHSCOPE_API_KEY"):
            return _rewrite_with_dashscope(user_input)
        # 其次使用 OpenAI API（兼容各种转发服务）
        elif os.getenv("OPENAI_API_KEY"):
            return _rewrite_with_openai(user_input)
        else:
            # 在 OpenClaw 环境中，Agent 会在调用前先改写查询
            # 所以这里直接用简单分词即可
            log.info("未配置 LLM API，使用简单分词（Agent 侧会处理查询改写）")
            return _fallback_simple_parse(user_input)

    return _fallback_simple_parse(user_input)


def _rewrite_with_dashscope(user_input: str) -> dict:
    """使用阿里百炼 DashScope API 改写查询"""
    import os
    try:
        from openai import OpenAI
    except ImportError:
        log.warning("未安装 openai 库，使用简单分词")
        return _fallback_simple_parse(user_input)

    client = OpenAI(
        api_key=os.getenv("DASHSCOPE_API_KEY"),
        base_url=os.getenv("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    )

    prompt = f"""你是一个PPT检索助手。用户想从2800+张临床试验相关的PPT页面中找到合适的内容。

用户需求：
{user_input}

请分析用户意图，提取关键信息，返回JSON格式（不要markdown代码块）：
{{
  "keywords": ["核心关键词列表，3-5个"],
  "must_have_topics": ["必须包含的主题标签，1-3个"],
  "exclude_topics": ["要排除的主题，比如痛点分析、竞品对比等"],
  "prefer_chart_types": ["偏好的图表类型，如架构图、流程图、数据表等"]
}}

可用的图表类型：流程图、架构图、组织架构图、数据表、柱状图、折线图、饼图、纯文字、示意图、其他

注意：
1. keywords 要同时包含中文全称和缩写（如 GCP 和 药物临床试验机构）
2. must_have_topics 是从 summary 中提取的关键概念
3. exclude_topics 要明确用户不想要的内容
4. prefer_chart_types 根据用户需求推断"""

    try:
        response = client.chat.completions.create(
            model=os.getenv("DASHSCOPE_MODEL", "qwen-plus"),
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=500
        )

        result_text = response.choices[0].message.content.strip()

        # 清理可能的 markdown 代码块
        if result_text.startswith("```"):
            lines = result_text.split("\n")
            result_text = "\n".join(lines[1:-1]) if len(lines) > 2 else result_text
            result_text = result_text.replace("```json", "").replace("```", "")

        result = json.loads(result_text)
        log.info(f"DashScope 改写查询: {result}")
        return result

    except Exception as e:
        log.error(f"DashScope 改写失败: {e}")
        return _fallback_simple_parse(user_input)


def _rewrite_with_openai(user_input: str) -> dict:
    """使用 OpenAI API 改写查询"""
    import os
    try:
        from openai import OpenAI
    except ImportError:
        log.warning("未安装 openai 库，使用简单分词")
        return _fallback_simple_parse(user_input)

    client = OpenAI(
        api_key=os.getenv("OPENAI_API_KEY"),
        base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    )

    prompt = f"""你是一个PPT检索助手。用户想从2800+张临床试验相关的PPT页面中找到合适的内容。

用户需求：
{user_input}

请分析用户意图，提取关键信息，返回JSON格式（不要markdown代码块）：
{{
  "keywords": ["核心关键词列表，3-5个"],
  "must_have_topics": ["必须包含的主题标签，1-3个"],
  "exclude_topics": ["要排除的主题，比如痛点分析、竞品对比等"],
  "prefer_chart_types": ["偏好的图表类型，如架构图、流程图、数据表等"]
}}

可用的图表类型：流程图、架构图、组织架构图、数据表、柱状图、折线图、饼图、纯文字、示意图、其他

注意：
1. keywords 要同时包含中文全称和缩写（如 GCP 和 药物临床试验机构）
2. must_have_topics 是从 summary 中提取的关键概念
3. exclude_topics 要明确用户不想要的内容
4. prefer_chart_types 根据用户需求推断"""

    try:
        response = client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=500
        )

        result_text = response.choices[0].message.content.strip()

        # 清理可能的 markdown 代码块
        if result_text.startswith("```"):
            lines = result_text.split("\n")
            result_text = "\n".join(lines[1:-1]) if len(lines) > 2 else result_text

        result = json.loads(result_text)
        log.info(f"LLM 改写查询: {result}")
        return result

    except Exception as e:
        log.error(f"LLM 改写失败: {e}")
        return _fallback_simple_parse(user_input)


def _fallback_simple_parse(user_input: str) -> dict:
    """简单的规则解析（当 LLM 不可用时）"""
    # 简单分词
    import re
    # 移除常见停用词
    stopwords = {"的", "了", "是", "和", "与", "或", "在", "有", "为", "做", "一份", "关于", "PPT", "ppt"}
    words = re.findall(r"[一-龥a-zA-Z0-9]+", user_input)
    keywords = [w for w in words if w not in stopwords and len(w) > 1]

    return {
        "keywords": keywords[:5],
        "must_have_topics": [],
        "exclude_topics": [],
        "prefer_chart_types": []
    }


def expand_synonyms(keywords: list, synonyms_dict: Optional[dict] = None) -> list:
    """
    扩展同义词

    Args:
        keywords: 原始关键词列表
        synonyms_dict: 同义词字典（如果为空则从配置加载）

    Returns:
        扩展后的关键词列表
    """
    if synonyms_dict is None:
        synonyms_dict = _load_synonyms()

    expanded = []
    for keyword in keywords:
        expanded.append(keyword)
        kw_lower = keyword.lower()
        # 查找同义词
        if kw_lower in synonyms_dict:
            expanded.extend(synonyms_dict[kw_lower])

    return list(set(expanded))  # 去重


def _load_synonyms() -> dict:
    """加载同义词字典"""
    from . import config
    synonyms_file = config.DATA_DIR / "synonyms.json"

    if not synonyms_file.exists():
        log.info("未找到 synonyms.json，使用内置同义词")
        return _builtin_synonyms()

    try:
        with open(synonyms_file, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        log.error(f"加载 synonyms.json 失败: {e}")
        return _builtin_synonyms()


def _builtin_synonyms() -> dict:
    """内置同义词字典"""
    return {
        "gcp": ["药物临床试验质量管理规范", "GCP机构", "药物临临床试验机构"],
        "ctms": ["临床试验项目管理系统", "项目管理系统"],
        "edc": ["电子数据采集", "电子数据采集系统", "数据采集系统"],
        "iit": ["研究者发起研究", "研究者发起临床研究"],
        "smo": ["临床试验现场管理", "现场管理组织"],
        "crc": ["临床研究协调员", "研究协调员"],
        "cra": ["临床研究监查员", "监查员"],
        "伦理": ["伦理审查", "伦理委员会", "IRB"],
        "受试者": ["受试者管理", "受试者招募", "患者招募"],
        "数垚": ["数垚科技", "数垚医疗", "shuyao"],
        "ai": ["人工智能", "智能化", "AI赋能"],
        "降本增效": ["降低成本", "提高效率", "成本优化"],
    }
