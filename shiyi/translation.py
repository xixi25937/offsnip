"""翻译核心：多翻译源（含 AI 翻译）、缓存、长句拆分、HTTP 连接复用"""

import atexit
import os
import re
import json
import time
import random
import hashlib
import subprocess
import threading
import requests
from requests.adapters import HTTPAdapter
from concurrent.futures import ThreadPoolExecutor

from shiyi.config import config, DATA_DIR, game_dict

_LOCAL_LOCK = threading.Lock()
_llama_proc = None
_llama_port = 18089
_llama_session = requests.Session()
_local_model_error = None
_glossary_cache_sig = None
_glossary_lower_map = {}


def _find_local_llama_and_model():
    """查找 data/llama/llama-server.exe 与 data/models/*.gguf"""
    server_exe = None
    llama_root = os.path.join(DATA_DIR, 'llama')
    if os.path.isdir(llama_root):
        for root, _, files in os.walk(llama_root):
            if 'llama-server.exe' in files:
                server_exe = os.path.join(root, 'llama-server.exe')
                break
    model_path = None
    models_root = os.path.join(DATA_DIR, 'models')
    if os.path.isdir(models_root):
        ggufs = [
            os.path.join(models_root, f) for f in os.listdir(models_root)
            if f.lower().endswith('.gguf')
        ]
        # 优先使用 HY-MT1.5 翻译专用模型
        ggufs.sort(key=lambda p: (0 if 'hy-mt' in os.path.basename(p).lower() else 1, p))
        if ggufs:
            model_path = ggufs[0]
    return server_exe, model_path


def _stop_llama_server():
    global _llama_proc
    if _llama_proc is not None:
        try:
            _llama_proc.terminate()
            _llama_proc.wait(timeout=3)
        except Exception:
            try:
                _llama_proc.kill()
            except Exception:
                pass
        _llama_proc = None


atexit.register(_stop_llama_server)


def _llama_healthy():
    try:
        r = _llama_session.get(f'http://127.0.0.1:{_llama_port}/health', timeout=1.5)
        return r.status_code == 200
    except Exception:
        return False


def _ensure_llama_server():
    """懒启动本地 llama-server（优先 Vulkan GPU，失败自动回退纯 CPU）"""
    global _llama_proc, _local_model_error
    if _llama_healthy():
        return True
    with _LOCAL_LOCK:
        if _llama_healthy():
            return True
        server_exe, model_path = _find_local_llama_and_model()
        if not server_exe or not model_path:
            _local_model_error = f'未找到本地模型或运行时: exe={server_exe}, model={model_path}'
            print(f'[translate_local] {_local_model_error}')
            return False

        creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        for ngl in ('99', '0'):
            _stop_llama_server()
            cmd = [
                server_exe,
                '-m', model_path,
                '--host', '127.0.0.1',
                '--port', str(_llama_port),
                '-c', '4096',
                '-ngl', ngl,
                '--log-disable',
            ]
            try:
                _llama_proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
            except Exception as e:
                _local_model_error = str(e)
                print(f'[translate_local] 启动 llama-server 失败: {e}')
                continue
            # 等待模型加载就绪（GPU 通常 2-5s，CPU 最多 30s）
            deadline = time.time() + (20 if ngl == '99' else 35)
            while time.time() < deadline:
                if _llama_proc.poll() is not None:
                    break
                if _llama_healthy():
                    _local_model_error = None
                    return True
                time.sleep(0.25)
        _local_model_error = 'llama-server 启动超时或崩溃'
        print(f'[translate_local] {_local_model_error}')
        return False


def _call_llama_chat(messages, max_tokens=512):
    url = f'http://127.0.0.1:{_llama_port}/v1/chat/completions'
    payload = {
        'model': 'local',
        'messages': messages,
        'temperature': 0.0,
        'top_p': 0.9,
        'max_tokens': max_tokens,
        'stream': False,
    }
    resp = _llama_session.post(url, json=payload, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    choices = data.get('choices') or []
    if choices:
        return choices[0].get('message', {}).get('content', '').strip()
    return None


def _lookup_glossary(text):
    """术语词典精确匹配（忽略大小写），适合软件按钮/参数标签"""
    global _glossary_cache_sig, _glossary_lower_map
    if not config.get('use_glossary', True) or not game_dict:
        return None
    sig = (id(game_dict), len(game_dict), hash(frozenset(game_dict.items())))
    if sig != _glossary_cache_sig:
        _glossary_lower_map = {
            k.strip().lower(): v for k, v in game_dict.items()
            if isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
        }
        # 兼容 OCR 在深色软件界面上偶发漏掉英文空格（如 VideoEncoder）
        for k, v in list(_glossary_lower_map.items()):
            compact = k.replace(' ', '')
            if compact and compact not in _glossary_lower_map:
                _glossary_lower_map[compact] = v
        _glossary_cache_sig = sig
    key = re.sub(r'\s+', ' ', text.strip()).lower().rstrip(':：')
    if key in _glossary_lower_map:
        suffix = '：' if text.strip().endswith((':', '：')) else ''
        return _glossary_lower_map[key] + suffix
    return None


def _dest_label_zh(dest):
    return {
        'zh-CN': '中文',
        'en': '英语',
        'ja': '日语',
        'ko': '韩语',
        'fr': '法语',
        'de': '德语',
        'es': '西班牙语',
    }.get(dest, '中文')


def translate_local(text, src='en', dest='zh-CN'):
    """本地离线翻译（腾讯混元 HY-MT1.5-1.8B GGUF + llama.cpp Vulkan/CPU），完全不联网"""
    if not text or not text.strip():
        return text
    if dest == 'zh-CN':
        hit = _lookup_glossary(text)
        if hit is not None:
            return hit
    if not _ensure_llama_server():
        return None
    target_name = _dest_label_zh(dest)
    prompt = f'将以下文本翻译为{target_name}，注意只需要输出翻译后的结果，不要额外解释：\n\n{text.strip()}'
    max_tokens = max(256, min(1024, len(text.strip()) * 2 + 64))
    try:
        out = _call_llama_chat([{'role': 'user', 'content': prompt}], max_tokens=max_tokens)
        if out:
            return out.strip().strip('"').strip("'")
    except Exception as e:
        print(f'[translate_local] 失败: {e}')
    return None


def translate_local_batch(texts, src='en', dest='zh-CN'):
    """批量本地离线翻译：优先查词典 + 去重，小批次按行号对齐，漏翻/英文残留单条重试"""
    if not texts:
        return []
    result = [None] * len(texts)
    unique_map = {}
    unique_items = []
    for i, t in enumerate(texts):
        if not t or not t.strip():
            result[i] = t
            continue
        if dest == 'zh-CN':
            hit = _lookup_glossary(t)
            if hit is not None:
                result[i] = hit
                continue
        norm = t.strip()
        if norm not in unique_map:
            unique_map[norm] = []
            unique_items.append(norm)
        unique_map[norm].append(i)
    if not unique_items:
        return result
    if not _ensure_llama_server():
        return [result[i] if result[i] is not None else texts[i] for i in range(len(texts))]

    # 1.8B 翻译专用模型在编号列表下会出现跨行错位，逐条独立翻译既更快（~0.2s/条）又零错位
    for orig_txt in unique_items:
        val = translate_local(orig_txt, src, dest)
        # 兼容无空格 OCR 长词（如 XTermsofService）未被翻译的情况：有大小写跳变时拆词重试一次
        if (dest == 'zh-CN' and (not val or val.strip() == orig_txt)
                and ' ' not in orig_txt and len(orig_txt) >= 10
                and len(re.findall(r'[a-z][A-Z]', orig_txt)) >= 1):
            spaced = re.sub(r'([a-z])([A-Z])', r'\1 \2', orig_txt)
            if spaced != orig_txt:
                retry = translate_local(spaced, src, dest)
                if retry and re.search(r'[\u4e00-\u9fff]', retry):
                    val = retry
        final_val = val.strip() if val and val.strip() else orig_txt
        for i in unique_map[orig_txt]:
            result[i] = final_val
    return [result[i] if result[i] is not None else texts[i] for i in range(len(texts))]

# ============================================================
# HTTP Session 复用（连接池，避免每条都重新握手）
# ============================================================

_session = requests.Session()
_adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8, max_retries=0)
_session.mount('http://', _adapter)
_session.mount('https://', _adapter)

# ============================================================
# 语言代码映射
# ============================================================

LANG_MAP = {
    'en': 'en', 'ja': 'ja', 'ko': 'ko', 'zh-CN': 'zh',
    'fr': 'fr', 'de': 'de', 'es': 'es',
}
BAIDU_LANG_MAP = {
    'en': 'en', 'ja': 'jp', 'ko': 'kor', 'zh-CN': 'zh',
    'fr': 'fra', 'de': 'de', 'es': 'spa',
}
DEEPL_LANG_MAP = {
    'en': 'EN', 'ja': 'JA', 'ko': 'KO', 'zh-CN': 'ZH',
    'fr': 'FR', 'de': 'DE', 'es': 'ES',
}


# ============================================================
# 翻译源
# ============================================================


def translate_baidu(text, src='en', dest='zh-CN', appid='', secret=''):
    """百度翻译"""
    if not appid or not secret:
        return None
    salt = str(random.randint(32768, 65536))
    sign_str = appid + text + salt + secret
    sign = hashlib.md5(sign_str.encode('utf-8')).hexdigest()
    url = 'https://fanyi-api.baidu.com/api/trans/vip/translate'
    params = {
        'q': text,
        'from': BAIDU_LANG_MAP.get(src, 'en'),
        'to': BAIDU_LANG_MAP.get(dest, 'zh'),
        'appid': appid,
        'salt': salt,
        'sign': sign,
    }
    try:
        resp = _session.get(url, params=params, timeout=15)
        result = resp.json()
        if result.get('error_code') == '0':
            return ''.join(item.get('dst', '') for item in result.get('trans_result', []))
    except Exception as e:
        print(f'[translate_baidu] 失败: {e}')
    return None


def translate_deepl(text, src='en', dest='zh-CN', api_key=''):
    """DeepL 翻译"""
    if not api_key:
        return None
    url = 'https://api-free.deepl.com/v2/translate'
    params = {
        'text': text,
        'source_lang': DEEPL_LANG_MAP.get(src, 'EN'),
        'target_lang': DEEPL_LANG_MAP.get(dest, 'ZH'),
        'auth_key': api_key,
    }
    try:
        resp = _session.post(url, data=params, timeout=15)
        result = resp.json()
        if 'translations' in result:
            return result['translations'][0]['text']
    except Exception as e:
        print(f'[translate_deepl] 失败: {e}')
    return None


def translate_mymemory(text, src='en', dest='zh-CN'):
    """MyMemory 免费翻译"""
    src_code = LANG_MAP.get(src, src)
    dest_code = LANG_MAP.get(dest, dest)
    url = 'https://api.mymemory.translated.net/get'
    params = {'q': text, 'langpair': f'{src_code}|{dest_code}'}
    try:
        resp = _session.get(url, params=params, timeout=10)
        result = resp.json()
        if 'responseData' in result and 'translatedText' in result['responseData']:
            return result['responseData']['translatedText']
    except Exception as e:
        print(f'[translate_mymemory] 失败: {e}')
    return None


def translate_youdao(text, src='en', dest='zh-CN', appid='', secret=''):
    """有道翻译（需注册）

    免费额度：48 万字符/月，国内速度快、稳定
    文档：https://ai.youdao.com/DOCSIRMA/html/trans/api/wbfy/index.html
    """
    if not appid or not secret:
        return None
    import time as _t
    import uuid as _uuid

    youdao_lang_map = {
        'en': 'en', 'ja': 'ja', 'ko': 'ko', 'zh-CN': 'zh-CHS',
        'fr': 'fr', 'de': 'de', 'es': 'es',
    }
    from_lang = youdao_lang_map.get(src, 'en')
    to_lang = youdao_lang_map.get(dest, 'zh-CHS')

    salt = _uuid.uuid4().hex
    curtime = str(int(_t.time()))
    # sign = sha1(appid + input + salt + curtime + secret)
    sign_str = appid + text + salt + curtime + secret
    import hashlib as _h
    sign = _h.sha1(sign_str.encode('utf-8')).hexdigest()

    url = 'https://openapi.youdao.com/api'
    params = {
        'q': text,
        'from': from_lang,
        'to': to_lang,
        'appKey': appid,
        'salt': salt,
        'sign': sign,
        'signType': 'v1',
        'curtime': curtime,
    }
    try:
        resp = _session.post(url, data=params, timeout=15)
        result = resp.json()
        if result.get('errorCode') == '0':
            return ''.join(result.get('translation', []))
        else:
            print(f'[translate_youdao] 错误码: {result.get("errorCode")}')
    except Exception as e:
        print(f'[translate_youdao] 失败: {e}')
    return None


def translate_google_free(text, src='en', dest='zh-CN'):
    """Google 免费翻译"""
    src_code = LANG_MAP.get(src, src)
    dest_code = LANG_MAP.get(dest, dest)
    url = 'https://translate.googleapis.com/translate_a/single'
    params = {
        'client': 'gtx',
        'sl': src_code,
        'tl': dest_code,
        'dt': 't',
        'q': text,
    }
    try:
        resp = _session.get(url, params=params, timeout=10,
                            headers={'User-Agent': 'Mozilla/5.0'})
        result = resp.json()
        if result and result[0]:
            return ''.join(seg[0] for seg in result[0] if seg[0])
    except Exception as e:
        print(f'[translate_google_free] 失败: {e}')
    return None


def translate_ai(text, src='en', dest='zh-CN', api_key='', base_url='', model=''):
    """AI 翻译（OpenAI 兼容接口）

    支持任意 OpenAI 兼容的 API：
      - 官方 OpenAI: https://api.openai.com/v1
      - 豆包/火山引擎: https://ark.cn-beijing.volces.com/api/v3
      - DeepSeek: https://api.deepseek.com/v1
      - 其他中转站
    """
    if not api_key or not model:
        return None

    if not base_url:
        base_url = 'https://api.openai.com/v1'

    base_url = base_url.rstrip('/')
    if not base_url.endswith('/chat/completions'):
        base_url = base_url + '/chat/completions'

    lang_name = {
        'en': 'English', 'ja': 'Japanese', 'ko': 'Korean',
        'zh-CN': 'Simplified Chinese', 'fr': 'French',
        'de': 'German', 'es': 'Spanish',
    }
    src_name = lang_name.get(src, src)
    dest_name = lang_name.get(dest, dest)

    prompt = (
        f'You are a professional translator. '
        f'Translate the following text from {src_name} to {dest_name}. '
        f'Only output the translation, no explanations, no quotes.\n\n'
        f'{text}'
    )

    headers = {
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {api_key}',
    }
    payload = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': 'You are a professional translator. Output only the translation.'},
            {'role': 'user', 'content': prompt},
        ],
        'temperature': 0.1,
        'max_tokens': 2000,
    }

    try:
        resp = _session.post(base_url, json=payload, headers=headers, timeout=15)
        result = resp.json()
        if 'choices' in result and result['choices']:
            return result['choices'][0]['message']['content'].strip()
        elif 'error' in result:
            print(f'[translate_ai] API错误: {result["error"]}')
    except Exception as e:
        print(f'[translate_ai] 失败: {e}')
    return None


def translate_ai_batch(texts, src='en', dest='zh-CN', api_key='', base_url='', model=''):
    """AI 批量翻译：一次请求翻译多条文本，大幅减少网络往返

    返回与 texts 等长的列表；翻译失败的条目回退为原文。
    """
    if not texts:
        return []
    if not api_key or not model:
        return None

    if not base_url:
        base_url = 'https://api.openai.com/v1'
    base_url = base_url.rstrip('/')
    if not base_url.endswith('/chat/completions'):
        base_url = base_url + '/chat/completions'

    lang_name = {
        'en': 'English', 'ja': 'Japanese', 'ko': 'Korean',
        'zh-CN': 'Simplified Chinese', 'fr': 'French',
        'de': 'German', 'es': 'Spanish',
    }
    src_name = lang_name.get(src, src)
    dest_name = lang_name.get(dest, dest)

    # 分批处理，每批最多 30 条或 4000 字符，避免超出 token 限制
    batches = []
    cur_batch = []
    cur_chars = 0
    max_batch_chars = 3500
    for i, t in enumerate(texts):
        if cur_chars + len(t) > max_batch_chars and cur_batch:
            batches.append(cur_batch)
            cur_batch = []
            cur_chars = 0
        cur_batch.append((i, t))
        cur_chars += len(t) + 10  # 每条约 10 字符的编号开销
    if cur_batch:
        batches.append(cur_batch)

    result = list(texts)  # 默认返回原文
    for batch in batches:
        batch_texts = [t for _, t in batch]
        numbered = '\n'.join(f'{i+1}. {t}' for i, t in enumerate(batch_texts))
        prompt = (
            f'Translate each line below from {src_name} to {dest_name}. '
            f'Keep the line numbers. Output ONLY the translated lines in the same numbered format.\n\n'
            f'{numbered}'
        )

        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {api_key}',
        }
        payload = {
            'model': model,
            'messages': [
                {'role': 'system', 'content': f'You are a professional {src_name}→{dest_name} translator. Output only the translation with line numbers.'},
                {'role': 'user', 'content': prompt},
            ],
            'temperature': 0.1,
            'max_tokens': 4000,
        }

        try:
            resp = _session.post(base_url, json=payload, headers=headers, timeout=30)
            resp.raise_for_status()
            result_data = resp.json()
            if 'choices' in result_data and result_data['choices']:
                content = result_data['choices'][0]['message']['content'].strip()
                # 解析返回内容，尝试多种格式
                translated = _parse_batch_response(content, len(batch_texts))
                for j, (orig_idx, _) in enumerate(batch):
                    if j < len(translated) and translated[j]:
                        result[orig_idx] = translated[j]
        except Exception as e:
            print(f'[translate_ai_batch] 批次失败: {e}')
            # 保留原文作为回退

    return result


def _parse_batch_response(content, expected_count):
    """解析 AI 批量翻译返回内容：优先按显式行号映射，杜绝漏行/多行导致整体错位"""
    by_num = {}
    for line in content.split('\n'):
        s = line.strip()
        if not s:
            continue
        m = re.match(r'^(\d+)\s*[.)\]:：、\-]\s*(.*)$', s)
        if m:
            idx = int(m.group(1))
            if 1 <= idx <= expected_count and (idx - 1) not in by_num:
                by_num[idx - 1] = m.group(2).strip()

    if by_num and len(by_num) >= max(1, expected_count // 2):
        return [by_num.get(i, '') for i in range(expected_count)]

    # 无显式行号时回退为按非空行顺序解析
    raw_lines = [
        l.strip() for l in content.split('\n')
        if l.strip() and not l.strip().startswith(('```', 'Translation', '翻译'))
    ]
    while len(raw_lines) < expected_count:
        raw_lines.append('')
    return raw_lines[:expected_count]


PROVIDERS = {
    'local': {
        'name': '本地离线 (HY-MT1.5)', 'func': translate_local, 'needs_key': False,
        'desc': '腾讯混元 HY-MT1.5-1.8B 本地 GPU/CPU 离线运行，无需联网和密钥',
    },
    'ai': {
        'name': 'AI 翻译', 'func': translate_ai, 'needs_key': True,
        'desc': '翻译质量最佳，支持上下文理解。需配置 API Key / 模型 / 地址',
    },
    'baidu': {
        'name': '百度翻译', 'func': translate_baidu, 'needs_key': True,
        'desc': '国内速度快，需注册 AppID/密钥，免费额度 1万字符/月',
    },
    'youdao': {
        'name': '有道翻译', 'func': translate_youdao, 'needs_key': True,
        'desc': '国内稳定，免费额度 48万字符/月，需注册 AppID/密钥',
    },
    'deepl': {
        'name': 'DeepL', 'func': translate_deepl, 'needs_key': True,
        'desc': '翻译质量最高，适合长文/文学，需注册 API Key，免费 50万字符/月',
    },
    'mymemory': {
        'name': 'MyMemory 免费', 'func': translate_mymemory, 'needs_key': False,
        'desc': '无需配置即用，速度一般，适合快速体验（每日有额度限制）',
    },
    'google_free': {
        'name': 'Google 免费（需代理）', 'func': translate_google_free, 'needs_key': False,
        'desc': '翻译质量好，但国内不可用，需自备代理。仅在能访问 Google 时选择',
    },
}


# ============================================================
# 翻译核心
# ============================================================

_translate_cache = {}
translate_pool = ThreadPoolExecutor(max_workers=8)
_MAX_CACHE_SIZE = 2000


def is_target_language(text, lang):
    patterns = {
        'en': [r'[a-zA-Z]'],
        'ja': [r'[\u3040-\u309F\u30A0-\u30FF]'],
        'ko': [r'[\uAC00-\uD7AF\u1100-\u11FF]'],
        'zh-CN': [r'[\u4E00-\u9FFF]'],
        'fr': [r'[a-zA-Z]'],
        'de': [r'[a-zA-Z]'],
        'es': [r'[a-zA-Z]'],
    }.get(lang, [])
    if not patterns:
        return True
    return bool(re.search('|'.join(patterns), text))


def _normalize_text(text):
    """归一化文本：去除多余空白、统一标点，让缓存更鲁棒"""
    if not text:
        return ''
    t = text.strip()
    t = re.sub(r'\s+', ' ', t)
    t = t.replace(' ", "', '", "')
    return t


def _cache_key(text, src, dest, provider=''):
    return f"{provider}|{src}|{dest}|{_normalize_text(text)}"


def split_sentences(text, max_len=480):
    """长文本按句末标点拆分，支持中英文混排

    先按标点拆分，单句过长则：
    - 英文：按空格拆词
    - 中文：按字符数硬切（在标点处优先切）
    """
    if not text or len(text) <= max_len:
        return [text] if text else []

    parts = re.split(r'(?<=[.!?。！？；;])\s+', text)
    parts = [p for p in parts if p.strip()]
    result = []
    for p in parts:
        if len(p) <= max_len:
            result.append(p)
        else:
            # 尝试按空格拆词（适用于英文）
            if ' ' in p:
                words = p.split()
                cur = ''
                for w in words:
                    if len(cur) + len(w) + 1 <= max_len:
                        cur = (cur + ' ' + w).strip()
                    else:
                        if cur:
                            result.append(cur)
                        cur = w
                if cur:
                    result.append(cur)
            else:
                # 中文/日文：按字符硬切，尽量在标点处断开
                i = 0
                while i < len(p):
                    end = min(i + max_len, len(p))
                    # 尝试在标点处断开，避免截断句子
                    if end < len(p):
                        for j in range(end, max(i + max_len // 2, i + 1), -1):
                            if j < len(p) and p[j - 1] in '。！？；.!?;':
                                end = j
                                break
                    result.append(p[i:end])
                    i = end
    return [r for r in result if r]


def translate_one(text, src='en', dest='zh-CN', provider=None):
    """翻译单条文本，带缓存和长句拆分"""
    if not text or not text.strip():
        return text

    provider_key = provider or config.get('translation_source', 'local')

    # 短 UI 词条优先查术语词典（无需等模型或网络）
    if dest == 'zh-CN':
        glossary_hit = _lookup_glossary(text)
        if glossary_hit is not None:
            return glossary_hit

    key = _cache_key(text, src, dest, provider_key)
    if key in _translate_cache:
        return _translate_cache[key]

    sentences = split_sentences(text, max_len=480)
    if not sentences:
        return text

    # AI 翻译源：整段由 worker 批量处理，此处仅单句调用
    if provider_key == 'ai':
        ai_cfg = config.get('ai', {})
        api_key = ai_cfg.get('api_key', '')
        base_url = ai_cfg.get('base_url', '')
        model = ai_cfg.get('model', '')
        if api_key and model:
            translated_parts = []
            for s in sentences:
                r = translate_ai(s, src, dest, api_key=api_key, base_url=base_url, model=model)
                # AI 失败回退到 mymemory（而非 google_free，国内不可用）
                if not r:
                    r = translate_mymemory(s, src, dest) or s
                translated_parts.append(r)
        else:
            # 未配置 AI key，直接走 mymemory 兜底
            translated_parts = [_translate_single_sentence(s, src, dest, 'mymemory') for s in sentences]

    elif provider_key in ('baidu', 'youdao', 'deepl'):
        # 有密钥的翻译源：逐句翻译，失败自动回退（_translate_single_sentence 内置回退链）
        translated_parts = [_translate_single_sentence(s, src, dest, provider_key) for s in sentences]

    else:
        # 无密钥翻译源（mymemory / google_free）：并行翻译各句子
        # 限制并发数避免被免费API限流
        from concurrent.futures import ThreadPoolExecutor as _TPE
        _sent_pool = _TPE(max_workers=min(2, len(sentences)))
        try:
            futures = {}
            for s in sentences:
                fut = _sent_pool.submit(_translate_single_sentence, s, src, dest, provider_key)
                futures[fut] = s

            translated_parts = []
            # 按原顺序收集结果
            _order_map = {}
            for fut in futures:
                idx = list(futures.keys()).index(fut)
                try:
                    result = fut.result(timeout=15)
                except Exception:
                    result = futures[fut]
                _order_map[idx] = result

            for i in range(len(sentences)):
                translated_parts.append(_order_map.get(i, sentences[i]))
        finally:
            _sent_pool.shutdown(wait=False)

    final = ' '.join(translated_parts) if len(translated_parts) > 1 else translated_parts[0]

    if len(_translate_cache) > _MAX_CACHE_SIZE:
        # 淘汰最旧的一半
        keys = list(_translate_cache.keys())
        for k in keys[:len(keys) // 2]:
            del _translate_cache[k]
    if final != text:
        _translate_cache[key] = final
    return final


def _translate_single_sentence(sentence, src, dest, provider_key):
    """翻译单个句子，带回退逻辑

    回退链：用户选择源 → mymemory（免费兜底）→ 原文
    绝不回退到 google_free（国内不可用）
    """
    prov = PROVIDERS.get(provider_key, PROVIDERS['mymemory'])
    func = prov['func']

    # 有密钥的源：传入凭据
    if provider_key == 'baidu':
        appid = config.get('baidu', {}).get('appid', '')
        secret = config.get('baidu', {}).get('secret', '')
        if appid and secret:
            r = func(sentence, src, dest, appid=appid, secret=secret)
        else:
            r = None
    elif provider_key == 'youdao':
        youdao_cfg = config.get('youdao', {})
        appid = youdao_cfg.get('appid', '')
        secret = youdao_cfg.get('secret', '')
        if appid and secret:
            r = func(sentence, src, dest, appid=appid, secret=secret)
        else:
            r = None
    elif provider_key == 'deepl':
        api_key = config.get('deepl', {}).get('api_key', '')
        if api_key:
            r = func(sentence, src, dest, api_key=api_key)
        else:
            r = None
    else:
        r = func(sentence, src, dest)

    # 本地离线模式：严格不回退到在线 API，避免网络失败拖慢体验
    if provider_key == 'local':
        return r if r else sentence

    # 回退链：用户源失败 → mymemory（免费兜底，国内可用）→ 原文
    if not r and provider_key != 'mymemory':
        r = translate_mymemory(sentence, src, dest)
    if not r:
        r = sentence
    return r
