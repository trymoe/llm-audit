import hashlib
import json
import random
import re
from collections import Counter


VARIED_PROBE_SET = "varied-v1"
NEEDLE_REGION = 0.05

NAMES = ("Mira", "Tomas", "Aiko", "Ravi", "Lena", "Omar", "Sofia", "Jun", "Priya", "Elias", "Nadia", "Kofi", "Yuki", "Mateo", "Hana", "Ivan", "Greta", "Samir")
PLACES = ("harbor", "north depot", "library", "east gate", "orchard", "bakery", "train yard", "clinic", "market hall", "river bridge", "workshop", "school annex", "ferry dock", "print shop")
NOUNS = ("crates", "lanterns", "maps", "bicycles", "jars", "ledgers", "tickets", "blankets", "lamps", "seed packets", "tool kits", "folders", "kettles", "ropes")
VERBS = ("moved", "counted", "repaired", "labeled", "delivered", "stacked", "inspected", "sorted", "packed", "returned", "painted", "weighed")
ADJECTIVES = ("busy", "narrow", "sunlit", "old", "freshly painted", "crowded", "small", "windy", "tidy", "drafty", "remote", "noisy")
TIMES = ("on Monday", "before noon", "after the storm", "at dawn", "late on Friday", "during the inspection", "last week", "this morning", "after lunch", "over the weekend")
LEVELS = ("INFO", "WARN", "DEBUG", "NOTICE", "TRACE")
SERVICES = ("worker", "scheduler", "gateway", "indexer", "billing", "cache", "mailer", "sync", "uploader", "planner")
ACTIONS = ("processed", "skipped", "queued", "flushed", "retried", "archived", "validated", "received", "dropped")
UNITS = ("items", "jobs", "rows", "events", "files", "messages", "batches")
COLORS = ("red", "blue", "green", "amber", "gray", "white", "violet", "teal", "black", "orange")
STATUSES = ("ok", "pending", "hold", "done", "late", "review", "open", "closed")
SINGULAR = ("valve", "panel", "hinge", "filter", "spring", "bracket", "gasket", "sensor", "cable", "fan")
ZH_NAMES = ("小林", "阿明", "王芳", "李雷", "陈静", "赵强", "周宁", "孙悦")
ZH_PLACES = ("码头", "图书馆", "果园", "车站", "集市", "工坊", "学校", "河岸", "仓库", "诊所", "面包店", "渡口")
ZH_NOUNS = ("木箱", "灯笼", "地图", "自行车", "账本", "车票", "毯子", "工具包", "水壶", "绳子")
ZH_VERBS = ("搬运了", "清点了", "修好了", "整理了", "送来了", "检查了", "打包了", "称了")
ZH_TIMES = ("周一", "上午", "暴雨过后", "清晨", "周五傍晚", "检查期间", "上周", "今天早上")
KEY_WORDS = ("falcon", "maple", "cobalt", "juniper", "onyx", "willow", "quartz", "heron", "saffron", "glacier", "lynx", "basalt")
LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"
METRICS = ("queue depth", "open connections", "heap mb", "pending writes", "cache hits", "active sessions", "lag seconds", "retries")
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

OPENINGS = {
    "en": ("Start from {x}.", "Begin with the number {x}.", "A counter starts at {x}.", "A tank holds {x} liters.", "You have {x} coins.", "Take the integer {x}.", "The score is {x}.", "Let the value be {x}.", "x is {x}.", "Your balance is {x} points.", "Initially there are {x} marbles."),
    "zh": ("从{x}开始。", "计数器初始为{x}。", "仓库里有{x}箱货物。", "设初始值为{x}。", "你手上有{x}枚硬币。"),
}
LEADS = {
    "en": ("Apply these operations in order:", "Perform the following steps one after another:", "Carry out each step below in turn:", "Do the following, in the order given:", "Now:", ""),
    "zh": ("按顺序执行：", "依次进行以下操作：", "接下来依次：", ""),
}
JOINERS = {"en": ("; then ", ", then ", "; next, ", ", and then ", ", followed by "), "zh": ("；然后", "，接着", "，再", "；随后")}
QUESTIONS = {
    "en": ("What is the final value?", "What number do you end up with?", "What is the result after the last step?", "Report the resulting number.", "What do you get at the end?", "Which number remains?", "Compute the outcome."),
    "zh": ("最终结果是多少？", "最后得到的数是多少？", "请给出最后的结果。"),
}
OPERATION_PHRASES = {
    "en": {"add": ("add {n}", "increase it by {n}", "plus {n}", "raise it by {n}", "add another {n}"),
           "subtract": ("subtract {n}", "take away {n}", "decrease it by {n}", "reduce it by {n}", "minus {n}"),
           "multiply": ("multiply by {n}", "multiply it by {n}", "scale it by a factor of {n}", "times {n}")},
    "zh": {"add": ("加{n}", "加上{n}", "增加{n}"), "subtract": ("减{n}", "减去{n}", "减少{n}"), "multiply": ("乘以{n}", "乘{n}", "变为原来的{n}倍")},
}
SPECIAL_MULTIPLY = {"en": {2: ("double it",), 3: ("triple it",)}, "zh": {2: ("翻一倍",), 3: ("变为三倍",)}}
RECORD_FORMATS = {
    "en": ("{key} = {value}", "{key}: {value}", "{key} -> {value}", "set {key} to {value}", "\"{key}\": {value}", "{key}\t{value}", "{key} | {value}"),
    "zh": ("{key} 的值为 {value}", "{key}：{value}", "{key} = {value}", "{key} | {value}"),
}
HEADERS = {
    "en": ("", "The following records were exported from an internal system.", "Reference material:", "Read the notes below carefully.", "Here is a long document."),
    "zh": ("", "以下是系统导出的记录。", "请阅读下面的资料。", "下面是一份较长的文档。"),
}
LOOKUPS = {
    "en": ("What value is stored for {key}?", "Find the value recorded for {key}.", "Look up {key} in the material above and report its value.", "Which number is associated with {key}?"),
    "zh": ("{key} 对应的数值是多少？", "请找出 {key} 记录的值。", "在上面的资料中查找 {key}，给出它的数值。"),
}
ABSENT_RULES = {"en": ("If that entry does not appear, answer -1.", "Use -1 if there is no such entry.", ""), "zh": ("如果没有该条目，回答 -1。", "")}


def label_rules(name, language):
    if language == "zh":
        return (f"最后单独一行写：{name}: <整数>。", f"请在最后一行按“{name}: <整数>”的格式给出结果。")
    return (f"Finish with exactly one line: {name}: <integer>.", f"End your reply with a single line in the form {name}: <integer>.", f"On the last line, write {name}: followed by the integer.")


def format_rules(answer_format, language, family):
    kind, name = answer_format["kind"], answer_format["name"]
    if kind == "label":
        return label_rules(name, language)
    if kind == "boxed":
        if language == "zh":
            return (r"把最终整数写在 \boxed{<整数>} 中。", r"最后用 \boxed{整数} 给出结果。")
        return (r"Put the final integer in \boxed{<integer>}.", r"Write the resulting integer as \boxed{<integer>}.")
    if kind == "tag":
        if language == "zh":
            return (f"把整数放在 <{name}></{name}> 标签中。", f"用 <{name}>整数</{name}> 的形式回答。")
        return (f"Put the integer inside <{name}></{name}> tags.", f"Answer in the form <{name}>integer</{name}>.")
    if family == "short":
        if language == "zh":
            return {"json_array": ("最后一行只写包含该整数的 JSON 数组。", "在最后单独一行输出只包含该整数的 JSON 数组。"),
                    "json_object": (f"最后一行只写 JSON 对象 {{\"{name}\": <整数>}}。", f"在最后单独一行输出 {{\"{name}\": <整数>}}。")}[kind]
        return {"json_array": ("End with a final line containing only a JSON array with that integer.", "On the last line, output only a one-element JSON array containing the integer."),
                "json_object": (f"End with a final line containing only the JSON object {{\"{name}\": <integer>}}.", f"On the last line, output only {{\"{name}\": <integer>}}.")}[kind]
    if language == "zh":
        return {"json_array": ("只输出一个只包含该整数的 JSON 数组。", "请只返回 JSON 数组，数组中只有这个整数。"),
                "json_object": (f"只输出 JSON 对象 {{\"{name}\": <整数>}}。", f"请返回形如 {{\"{name}\": <整数>}} 的 JSON，不要输出其他内容。")}[kind]
    return {"json_array": ("Return a JSON array containing only the integer.", "Output only a JSON array with that one integer.", "Reply with nothing but a one-element JSON array."),
            "json_object": (f"Reply with only a JSON object of the form {{\"{name}\": <integer>}}.", f"Return JSON like {{\"{name}\": <integer>}} and nothing else.")}[kind]


def choose_format(rng, language, family):
    kinds = ("label", "tag", "boxed", "json_object", "json_array") if family == "short" else ("label", "json_array", "json_object", "tag", "boxed")
    kind = rng.choice(kinds)
    if kind == "label":
        name = rng.choice(("ANSWER", "Final answer", "RESULT", "Value")) if language == "en" else rng.choice(("答案", "结果", "ANSWER"))
    elif kind == "json_object":
        name = rng.choice(("answer", "value", "result"))
    elif kind == "tag":
        name = rng.choice(("answer", "result", "final"))
    else:
        name = None
    return {"kind": kind, "name": name}


def operation_phrase(rng, language, vocabulary, special, operation, amount):
    options = tuple(vocabulary[operation])
    if operation == "multiply" and special:
        options = options + SPECIAL_MULTIPLY[language].get(amount, ())
    return rng.choice(options).format(n=amount)


def short_prompt(rng, bundle, language):
    initial = rng.randrange(10, 40)
    operations = []
    for _ in range(bundle):
        operation = rng.choice(("add", "subtract", "multiply"))
        amount = rng.randrange(2, 4) if operation == "multiply" else rng.randrange(2, 10)
        operations.append([operation, amount])
    vocabulary = {operation: rng.sample(OPERATION_PHRASES[language][operation], rng.randint(1, 2)) for operation in ("add", "subtract", "multiply")}
    special = rng.random() < 0.5
    phrases = [operation_phrase(rng, language, vocabulary, special, operation, amount) for operation, amount in operations]
    space = " " if language == "en" else ""
    opening = rng.choice(OPENINGS[language]).format(x=initial)
    lead = rng.choice(LEADS[language])
    question = rng.choice(QUESTIONS[language])
    answer_format = choose_format(rng, language, "short")
    rule = rng.choice(format_rules(answer_format, language, "short"))
    layout = rng.choice(("inline", "numbered", "bulleted", "steps"))
    if layout == "inline":
        body = rng.choice(JOINERS[language]).join(phrases) + ("." if language == "en" else "。")
        lines = [space.join(part for part in (opening, lead, body) if part)]
    else:
        lines = [opening] + ([lead] if lead else [])
        for position, phrase in enumerate(phrases, 1):
            if layout == "numbered":
                lines.append(f"{position}. {phrase}")
            elif layout == "bulleted":
                lines.append(f"- {phrase}")
            else:
                lines.append(f"Step {position}: {phrase}" if language == "en" else f"第{position}步：{phrase}")
    if rng.random() < 0.25:
        lines = [rule] + lines + [question]
    elif rng.random() < 0.5:
        lines = lines + [question + space + rule]
    else:
        lines = lines + [question, rule]
    return "\n".join(lines), {"initial": initial, "operations": operations}, answer_format


def make_key(rng, style):
    if style == 0:
        return f"entry_{rng.randrange(100000, 1000000)}"
    if style == 1:
        return "ID-" + "".join(rng.choice(LETTERS) for _ in range(4)) + str(rng.randrange(100, 1000))
    if style == 2:
        return "sku_" + "".join(rng.choice(LETTERS.lower()) for _ in range(3)) + str(rng.randrange(1000, 10000))
    if style == 3:
        return f"acct-{rng.randrange(10000, 100000)}"
    if style == 4:
        return f"{rng.choice(KEY_WORDS)}_{rng.choice(KEY_WORDS)}_{rng.randrange(10, 100)}"
    return f"ref:{rng.randrange(1000, 10000)}-{rng.choice(LETTERS)}{rng.choice(LETTERS)}"


def prose_patterns(rng):
    return (
        lambda r: f"{r.choice(NAMES)} {r.choice(VERBS)} {r.randrange(2, 400)} {r.choice(NOUNS)} near the {r.choice(ADJECTIVES)} {r.choice(PLACES)} {r.choice(TIMES)}.",
        lambda r: f"The {r.choice(ADJECTIVES)} {r.choice(PLACES)} kept {r.randrange(2, 400)} {r.choice(NOUNS)} {r.choice(TIMES)}.",
        lambda r: f"{r.choice(TIMES).capitalize()}, {r.choice(NAMES)} and {r.choice(NAMES)} {r.choice(VERBS)} the {r.choice(NOUNS)} at the {r.choice(PLACES)}.",
        lambda r: f"Nobody expected {r.randrange(2, 90)} {r.choice(NOUNS)} at the {r.choice(PLACES)}, but {r.choice(NAMES)} {r.choice(VERBS)} them anyway.",
        lambda r: f"A note from {r.choice(NAMES)}: the {r.choice(NOUNS)} by the {r.choice(PLACES)} were {r.choice(VERBS)} {r.choice(TIMES)}.",
        lambda r: f"There were {r.randrange(2, 400)} {r.choice(ADJECTIVES)} {r.choice(NOUNS)} beside the {r.choice(PLACES)}.",
    )


def log_patterns(rng):
    style = rng.randrange(4)

    def stamp(r):
        year, month, day, hour, minute, second = r.randrange(2024, 2028), r.randrange(1, 13), r.randrange(1, 29), r.randrange(24), r.randrange(60), r.randrange(60)
        if style == 0:
            return f"{year}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}Z"
        if style == 1:
            return f"{MONTHS[month - 1]} {day} {hour:02d}:{minute:02d}:{second:02d}"
        if style == 2:
            return f"{year}/{month:02d}/{day:02d} {hour:02d}.{minute:02d}"
        return str(r.randrange(1700000000, 1900000000))
    return (
        lambda r: f"{stamp(r)} {r.choice(LEVELS)} {r.choice(SERVICES)}-{r.randrange(1, 40)} {r.choice(ACTIONS)} {r.randrange(1, 5000)} {r.choice(UNITS)} in {r.randrange(1, 900)} ms",
        lambda r: f"[{r.choice(LEVELS)}] {stamp(r)} {r.choice(SERVICES)}: {r.choice(ACTIONS)} batch {r.randrange(1, 99999)} ({r.randrange(1, 500)} {r.choice(UNITS)})",
        lambda r: f"{stamp(r)} {r.choice(SERVICES)}[{r.randrange(100, 99999)}] {r.choice(LEVELS).lower()} {r.choice(METRICS)} {r.randrange(0, 900)}",
        lambda r: f"{r.choice(SERVICES)}.{r.choice(SERVICES)} latency_p95={r.randrange(1, 2000)}ms errors={r.randrange(0, 40)} at {stamp(r)}",
    )


def table_patterns(rng):
    separator = rng.choice((",", ";", " | ", "\t", " / "))
    return (
        lambda r: separator.join((str(r.randrange(1000, 99999)), r.choice(COLORS), r.choice(SINGULAR), f"{r.randrange(1, 999)}.{r.randrange(10)}", r.choice(STATUSES))),
        lambda r: separator.join((r.choice(SINGULAR), str(r.randrange(1, 500)), r.choice(COLORS), r.choice(STATUSES), f"{r.randrange(1, 31)}/{r.randrange(1, 13)}")),
        lambda r: separator.join((r.choice(STATUSES), r.choice(SINGULAR), str(r.randrange(1, 900)))),
    )


def inventory_patterns(rng):
    return (
        lambda r: f"Shelf {r.choice(LETTERS)}{r.randrange(1, 60)} holds {r.randrange(1, 300)} {r.choice(NOUNS)} and {r.randrange(1, 40)} {r.choice(NOUNS)}.",
        lambda r: f"Bin {r.randrange(1, 900)}: {r.randrange(1, 300)} {r.choice(NOUNS)}, status {r.choice(STATUSES)}.",
        lambda r: f"Aisle {r.randrange(1, 30)} was restocked with {r.randrange(1, 200)} {r.choice(COLORS)} {r.choice(NOUNS)} {r.choice(TIMES)}.",
    )


def note_patterns(rng):
    return (
        lambda r: f"- Follow up with {r.choice(NAMES)} about the {r.choice(PLACES)} schedule.",
        lambda r: f"- {r.choice(NAMES)} will check {r.randrange(2, 200)} {r.choice(NOUNS)} at the {r.choice(PLACES)} {r.choice(TIMES)}.",
        lambda r: f"* Reminder: {r.choice(NOUNS)} for the {r.choice(PLACES)} are due {r.choice(TIMES)}.",
        lambda r: f"- Agreed: {r.choice(NAMES)} owns the {r.choice(ADJECTIVES)} {r.choice(PLACES)} review.",
    )


def chinese_patterns(rng):
    return (
        lambda r: f"{r.choice(ZH_TIMES)}，{r.choice(ZH_NAMES)}在{r.choice(ZH_PLACES)}{r.choice(ZH_VERBS)}{r.randrange(2, 400)}个{r.choice(ZH_NOUNS)}。",
        lambda r: f"第{r.randrange(1, 900)}条记录：{r.choice(ZH_PLACES)}附近有{r.randrange(2, 400)}个{r.choice(ZH_NOUNS)}。",
        lambda r: f"{r.choice(ZH_NAMES)}说{r.choice(ZH_PLACES)}里还剩{r.randrange(2, 400)}个{r.choice(ZH_NOUNS)}，{r.choice(ZH_TIMES)}再来清点。",
        lambda r: f"{r.choice(ZH_PLACES)}的{r.choice(ZH_NOUNS)}在{r.choice(ZH_TIMES)}被{r.choice(ZH_NAMES)}{r.choice(ZH_VERBS)[:-1]}过。",
    )


FILLER_STYLES = {
    "en": (prose_patterns, log_patterns, table_patterns, inventory_patterns, note_patterns),
    "zh": (chinese_patterns, log_patterns, table_patterns),
}


def long_prompt(rng, language):
    target = rng.randrange(34000, 38001)
    key_style = rng.randrange(6)
    key = make_key(rng, key_style)
    value = rng.randrange(100000, 1000000)
    record = rng.choice(RECORD_FORMATS[language])
    styles = FILLER_STYLES[language]
    chosen = rng.sample(range(len(styles)), rng.randint(1, min(3, len(styles))))
    pool = []
    for index in chosen:
        patterns = styles[index](rng)
        pool.extend(rng.sample(patterns, rng.randint(2, len(patterns))))
    distractors = []
    for _ in range(rng.randint(3, 12)):
        candidate = make_key(rng, key_style)
        while candidate == key or candidate in distractors:
            candidate = make_key(rng, key_style)
        distractors.append(candidate)
    header = rng.choice(HEADERS[language])
    lookup = rng.choice(LOOKUPS[language]).format(key=key)
    absent = rng.choice(ABSENT_RULES[language])
    answer_format = choose_format(rng, language, "long")
    rule = rng.choice(format_rules(answer_format, language, "long"))
    lines = []
    length = len(header)
    while length < target:
        line = rng.choice(pool)(rng)
        lines.append(line)
        length += len(line) + 1
    for distractor in distractors:
        lines.insert(rng.randrange(len(lines) + 1), record.format(key=distractor, value=rng.randrange(100000, 1000000)))
    offset = rng.randrange(int(NEEDLE_REGION * target))
    position = 0
    consumed = len(header)
    while position < len(lines) and consumed + len(lines[position]) + 1 <= offset:
        consumed += len(lines[position]) + 1
        position += 1
    lines.insert(position, record.format(key=key, value=value))
    space = " " if language == "en" else ""
    closing = [space.join(part for part in (lookup, absent) if part), rule]
    if rng.random() < 0.5:
        closing = [space.join(part for part in (lookup, absent, rule) if part)]
    prompt = "\n".join(([header] if header else []) + lines + closing)
    return prompt, {"key": key, "value": value}, answer_format


def make_varied_probe(seed, index, family, bundle=13):
    if family not in ("short", "long") or type(bundle) is not int or not 1 <= bundle <= 16:
        raise ValueError("invalid probe configuration")
    rng = random.Random(f"{VARIED_PROBE_SET}:{seed}:{index}:{family}")
    language = "zh" if rng.random() < 0.2 else "en"
    if family == "short":
        prompt, spec, answer_format = short_prompt(rng, bundle, language)
    else:
        prompt, spec, answer_format = long_prompt(rng, language)
    task = {"id": f"{family}-{index:05d}", "family": family, "probe_set": VARIED_PROBE_SET, "language": language,
            "answer_format": answer_format, "spec": spec, "prompt": prompt,
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest()}
    task["expected"] = independent_varied_answer(task)
    return task


def independent_varied_answer(task):
    spec = task["spec"]
    prompt = task["prompt"]
    if task["family"] == "short":
        value = spec["initial"]
        if type(value) is not int or str(value) not in prompt:
            raise ValueError("short probe starting value is not in the prompt")
        for operation, amount in spec["operations"]:
            if type(amount) is not int:
                raise ValueError("short probe amount must be an integer")
            if operation == "add":
                value += amount
            elif operation == "subtract":
                value -= amount
            elif operation == "multiply":
                value *= amount
            else:
                raise ValueError("unknown short probe operation")
        return [value]
    key = spec["key"]
    if not isinstance(key, str) or prompt.count(key) != 2:
        raise ValueError("lookup key must appear once in the records and once in the question")
    line = next(line for line in prompt.splitlines() if key in line)
    if type(spec["value"]) is not int or str(spec["value"]) not in line:
        raise ValueError("lookup value is not on the key line")
    return [spec["value"]]


def strip_fence(text):
    if text.startswith("```") and text.endswith("```") and len(text) >= 6:
        return "\n".join(text.splitlines()[1:-1]).strip()
    return text


def json_candidates(text):
    cleaned = strip_fence(text)
    candidates = [cleaned]
    fenced = re.findall(r"```(?:json)?\s*\n(.*?)\n```", text, flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        candidates.append(fenced[-1].strip())
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if lines:
        candidates.append(lines[-1])
    return candidates


def extract_varied(text, answer_format):
    kind, name = answer_format.get("kind"), answer_format.get("name")
    if kind == "label":
        matches = re.findall(rf"(?im)^\s*{re.escape(name)}\s*[:：]\s*(-?\d+)\s*[.!。]?\s*$", text)
        return int(matches[0]) if len(matches) == 1 else None
    if kind == "tag":
        matches = re.findall(rf"<{re.escape(name)}>\s*(-?\d+)\s*</{re.escape(name)}>", text)
        return int(matches[0]) if len(matches) == 1 else None
    if kind == "boxed":
        matches = re.findall(r"\\boxed\{\s*(-?\d+)\s*\}", text)
        return int(matches[0]) if len(matches) == 1 else None
    for candidate in json_candidates(text):
        try:
            data = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if kind == "json_array" and isinstance(data, list) and len(data) == 1 and type(data[0]) is int:
            return data[0]
        if kind == "json_object" and isinstance(data, dict) and list(data) == [name] and type(data[name]) is int:
            return data[name]
    return None


def score_varied(response, task):
    if response.get("error"):
        return 0
    value = extract_varied(response.get("text", "").strip(), task["answer_format"])
    return int(value is not None and [value] == task["expected"])


TOKEN = re.compile(r"[a-z]+|\d+|[\u4e00-\u9fff]|[^\sa-z\d]")


def shingles(prompt, size):
    tokens = ["#" if token.isdigit() else token for token in TOKEN.findall(prompt.lower())]
    return {tuple(tokens[i:i + size]) for i in range(len(tokens) - size + 1)}


def signature_coverage(prompts, size=5, signatures=5):
    if not prompts or type(size) is not int or size < 1 or type(signatures) is not int or signatures < 1:
        raise ValueError("signature coverage needs prompts, a positive shingle size and a positive signature count")
    sets = [shingles(prompt, size) for prompt in prompts]
    remaining = set(range(len(sets)))
    chosen = []
    coverage = []
    for _ in range(signatures):
        counts = Counter(shingle for index in remaining for shingle in sets[index])
        if not counts:
            break
        best = max(counts.items(), key=lambda item: (item[1], item[0]))[0]
        remaining = {index for index in remaining if best not in sets[index]}
        chosen.append(" ".join(best))
        coverage.append(1 - len(remaining) / len(sets))
    return {"probes": len(sets), "shingle_tokens": size, "greedy_signatures": chosen, "cumulative_coverage": coverage}
