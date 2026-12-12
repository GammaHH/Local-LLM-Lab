"""Fixed, auto-graded prompt set for comparing quantisations of one model.

Same prompts, temperature 0, no thinking, for every quant. Every item has an
answer the grader can check without a model. Execution of model-written code is
deliberately absent (CLAUDE.md: model code runs only in the Docker sandbox).
The set is small and meant to expose gross quantisation damage, not to rank
models; a pass-rate gap of a few items is noise.
"""
import json
import re

SIMPLIFIED = "内页这时间说话为会应对发关开处们个"  # simplified-only forms


def num(text, want):
    return any(float(x.replace(",", "")) == want for x in re.findall(r"-?\d[\d,]*\.?\d*", text))


def has(*words):
    return lambda t: all(w.lower() in t.lower() for w in words)


def trad(*words):
    return lambda t: all(w in t for w in words) and not any(c in t for c in SIMPLIFIED)


def jsonobj(**want):
    def check(t):
        m = re.search(r"\{.*\}", t, re.S)
        try:
            obj = json.loads(m.group(0)) if m else {}
        except ValueError:
            return False
        return all(obj.get(k) == v for k, v in want.items())
    return check


# (category, prompt, checker)
TASKS = [
    ("arithmetic", "Compute 37 * 43. Answer with the number only.", lambda t: num(t, 1591)),
    ("arithmetic", "A train travels 180 km in 2.5 hours. What is its average speed in km/h? Number only.", lambda t: num(t, 72)),
    ("arithmetic", "What is 15% of 840? Number only.", lambda t: num(t, 126)),
    ("arithmetic", "Compute 2^10 + 3^4. Number only.", lambda t: num(t, 1105)),
    ("arithmetic", "If 3x + 7 = 40, what is x? Number only.", lambda t: num(t, 11)),
    ("arithmetic", "How many seconds are in 3 hours? Number only.", lambda t: num(t, 10800)),
    ("reading", "What does this Python print?\nxs = [3, 1, 2]\nxs.sort()\nprint(xs[0] + xs[-1])", lambda t: num(t, 4)),
    ("reading", "What does this Python print?\nprint(len(set('mississippi')))", lambda t: num(t, 4)),
    ("reading", "What does this Python print?\nd = {'a': 1}\nd['b'] = d['a'] + 1\nprint(sum(d.values()))", lambda t: num(t, 3)),
    ("reading", "What does this Python print?\nprint(''.join(reversed('abc')) + str(7 // 2))", lambda t: has("cba3")(t)),
    ("logic", "All bloops are razzies. All razzies are lazzies. Are all bloops lazzies? Answer yes or no.", has("yes")),
    ("logic", "Tom is taller than Ann. Ann is taller than Raj. Who is the shortest? One word.", has("raj")),
    ("logic", "I have 5 apples, eat 2, buy 6, give away 4. How many are left? Number only.", lambda t: num(t, 5)),
    ("extraction", 'Extract JSON with keys "name" and "age" (number) from: "Maria Lopez, 34, lives in Porto." Output JSON only.', jsonobj(name="Maria Lopez", age=34)),
    ("extraction", 'Extract JSON with keys "city" and "temp_c" (number) from: "It was 21 degrees Celsius in Osaka today." Output JSON only.', jsonobj(city="Osaka", temp_c=21)),
    ("extraction", 'Extract JSON with keys "item" and "qty" (number) from: "Please send 12 notebooks." Output JSON only.', jsonobj(item="notebooks", qty=12)),
    ("zh-TW", "請用繁體中文一句話說明什麼是資料庫索引，句中必須出現「查詢」。", trad("查詢")),
    ("zh-TW", "請把這句翻成繁體中文：The meeting is postponed until Friday.", trad("星期五")),
    ("zh-TW", "請用繁體中文回答：台灣的首都是哪一個城市？", trad("台北")),
    ("zh-TW", "請用繁體中文列出三種常見的排序演算法名稱，必須包含「快速排序」。", trad("快速排序")),
]

TOOLS = [
    {"type": "function", "function": {"name": "get_weather", "description": "Weather for a city",
     "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a text file",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "run_tests", "description": "Run the project's tests",
     "parameters": {"type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]}}},
]
TOOL_TASKS = [
    ("What is the weather in Taipei right now?", "get_weather", "city", "Taipei"),
    ("Show me the contents of docs/notes.md", "read_file", "path", "docs/notes.md"),
    ("Run the tests in tests/test_api.py", "run_tests", "target", "tests/test_api.py"),
    ("Is it raining in Kyoto?", "get_weather", "city", "Kyoto"),
]


def grade_tool(choice, name, key, value):
    calls = (choice.get("message") or {}).get("tool_calls") or []
    try:
        args = json.loads(calls[0]["function"]["arguments"])
        return calls[0]["function"]["name"] == name and args.get(key) == value
    except (IndexError, KeyError, ValueError, TypeError):
        return False
