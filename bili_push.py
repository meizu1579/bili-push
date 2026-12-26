#!/usr/bin/env python3
# bili_push.py — 轮询 B 站关注动态 + 消息未读，变化即推送到手机
# 用法: python3 bili_push.py --once  |  python3 bili_push.py
import base64, json, os, random, sys, time, urllib.request, urllib.parse

HOME = os.path.expanduser("~")
CFG = os.path.join(HOME, "bili_push.json")
STATE = os.path.join(HOME, ".bili_push_state.json")
API = "https://api.bilibili.com"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"

def get(path, cookie):
    req = urllib.request.Request(API + path, headers={
        "User-Agent": UA,
        "Referer": "https://www.bilibili.com/",
        "Cookie": cookie,
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read())
    if d.get("code") != 0:
        raise RuntimeError('%s code=%s %s' % (path, d.get("code"), d.get("message")))
    return d.get("data") or {}

def _hdr(s):
    return "=?UTF-8?B?" + base64.b64encode(s.encode()).decode() + "?="

def push(cfg, title, text, link=None):
    ch = cfg.get("channel", "ntfy")
    if ch == "ntfy":
        u = cfg["ntfy_server"].rstrip("/") + "/" + cfg["ntfy_topic"]
        h = {"Priority": "default", "Title": _hdr(title)}
        if link:
            h["Click"] = link
        req = urllib.request.Request(u, data=text.encode(), headers=h)
        urllib.request.urlopen(req, timeout=20).read()
    elif ch == "bark":
        u = "https://api.day.app/" + cfg["bark_key"] + "/" + \
            urllib.parse.quote(title) + "/" + urllib.parse.quote(text)
        urllib.request.urlopen(u, timeout=20).read()

TYPE = {
    "DYNAMIC_TYPE_AV": "投稿视频", "DYNAMIC_TYPE_DRAW": "图文",
    "DYNAMIC_TYPE_WORD": "动态", "DYNAMIC_TYPE_FORWARD": "转发",
    "DYNAMIC_TYPE_ARTICLE": "专栏", "DYNAMIC_TYPE_LIVE_RCMD": "直播",
    "DYNAMIC_TYPE_PGC": "番剧", "DYNAMIC_TYPE_UGC_SEASON": "合集",
}

def dyn_text(item):
    m = item.get("modules") or {}
    author = (m.get("module_author") or {}).get("name", "?")
    d = m.get("module_dynamic") or {}
    desc = (d.get("desc") or {}).get("text") or ""
    if not desc:
        major = d.get("major") or {}
        for k in ("archive", "opus", "article", "draw", "ugc_season"):
            v = major.get(k)
            if isinstance(v, dict):
                desc = v.get("title") or (v.get("desc") or {}).get("text") or ""
                if desc:
                    break
    kind = TYPE.get(item.get("type"), "")
    text = desc.strip()[:80] or ("发布了" + kind)
    return author, (kind + "｜" + text if kind else text)

def check_dynamic(cfg, st):
    data = get("/x/polymer/web-dynamic/v1/feed/all"
               "?type=all&page=1&features=itemOpusStyle", cfg["cookie"])
    items = data.get("items") or []
    baseline = "seen" not in st
    seen = st.setdefault("seen", [])
    seen_set = set(seen)
    fresh = []
    for it in items:
        tag = ((it.get("modules") or {}).get("module_tag") or {}).get("text") or ""
        if "置顶" in tag:
            continue
        iid = it.get("id_str")
        if iid and iid not in seen_set:
            seen.append(iid)
            seen_set.add(iid)
            fresh.append(it)
    if len(seen) > 500:
        del seen[:-500]
    if baseline:
        print("[动态] 首次基线，已记录", len(seen), "条", flush=True)
        return
    if not fresh:
        print("[动态] 无新动态", flush=True)
        return
    pairs = [dyn_text(it) for it in reversed(fresh)]
    names = []
    for a, _ in pairs:
        if a not in names:
            names.append(a)
    if len(names) == 1:
        title = names[0] + " 发新动态了"
    elif len(names) == 2:
        title = names[0] + "、" + names[1] + " 发新动态了"
    else:
        title = "、".join(names[:2]) + " 等%d位UP发新动态" % len(names)
    body = "\n".join(a + "：" + t for a, t in pairs)[:500]
    link = ("https://t.bilibili.com/" + fresh[0]["id_str"]
            if len(fresh) == 1 and fresh[0].get("id_str") else None)
    push(cfg, title, body, link)
    print("[动态] 新动态", len(fresh), title, flush=True)

def check_unread(cfg, st):
    d = get("/x/msgfeed/unread?build=0&mobi_app=web&web_location=333.1365",
            cfg["cookie"])
    cur = {k: int(d.get(k) or 0) for k in ("at", "reply", "like", "sys_msg")}
    baseline = "unread" not in st
    old = st.setdefault("unread", cur)
    if baseline:
        print("[消息] 首次基线", cur, flush=True)
        return
    parts = []
    for k, name in (("reply", "回复"), ("at", "@"), ("like", "点赞"), ("sys_msg", "系统")):
        if cur[k] > int(old.get(k, 0)):
            parts.append("%s+%d" % (name, cur[k] - int(old[k])))
    st["unread"] = cur
    if parts:
        push(cfg, "B站消息未读", "，".join(parts))
        print("[消息]", "，".join(parts), flush=True)
    else:
        print("[消息] 无新增", flush=True)

def main():
    cfg = json.load(open(CFG))
    st = json.load(open(STATE)) if os.path.exists(STATE) else {}
    once = "--once" in sys.argv
    while True:
        for fn, key in ((check_dynamic, "check_dynamic"), (check_unread, "check_unread")):
            if not cfg.get(key, True):
                continue
            try:
                fn(cfg, st)
            except Exception as e:
                print("错误:", e, file=sys.stderr, flush=True)
        json.dump(st, open(STATE, "w"), ensure_ascii=False)
        if once:
            break
        wait = cfg.get("interval", 300) + random.uniform(0, cfg.get("jitter", 0))
        print("下次检查: %.0f 秒后" % wait, flush=True)
        time.sleep(wait)

if __name__ == "__main__":
    main()
