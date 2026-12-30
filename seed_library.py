"""Public seed exchange: upload axes only; local settings are never sent."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from combat_seed import decode_seed

SERVICE_URL = 'https://wwbs-seed-library-gaby.netlify.app/.netlify/functions/seeds'
MAX_RESPONSE_BYTES = 1024*1024
MAX_AUTHOR_LENGTH = 24
MAX_DESCRIPTION_LENGTH = 200
AUTHOR_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
DESCRIPTION_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def _request(query=None, payload=None, *, opener=urllib.request.urlopen):
    url = SERVICE_URL+('?' + urllib.parse.urlencode(query) if query else '')
    data = json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, headers={
        'User-Agent': 'WWBS/1.5.4', 'Accept': 'application/json', 'Content-Type': 'application/json'},
        method='POST' if data is not None else 'GET')
    try:
        with opener(request, timeout=20) as response:
            body = response.read(MAX_RESPONSE_BYTES+1)
    except urllib.error.HTTPError as exc:
        try:
            error = json.loads(exc.read(4096)).get('error')
        except (ValueError, AttributeError):
            error = None
        raise RuntimeError(str(error or f'种子库请求失败（{exc.code}），请稍后重试')) from exc
    except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
        raise RuntimeError('无法连接在线种子库，请检查网络后重试') from exc
    if len(body) > MAX_RESPONSE_BYTES:
        raise ValueError('种子库返回内容过大')
    result = json.loads(body)
    if not isinstance(result, dict):
        raise ValueError('种子库返回格式无效')
    return result


def normalize_author(author: str) -> str:
    if not isinstance(author, str) or AUTHOR_CONTROL.search(author) or len(author.strip()) > MAX_AUTHOR_LENGTH:
        raise ValueError(f"作者名称最多 {MAX_AUTHOR_LENGTH} 字，且只能填写一行。")
    return author.strip()


def normalize_description(description: str) -> str:
    if not isinstance(description, str):
        raise ValueError(f"简介最多 {MAX_DESCRIPTION_LENGTH} 字。")
    text = description.replace('\r\n', '\n').replace('\r', '\n').strip()
    if DESCRIPTION_CONTROL.search(text) or len(text) > MAX_DESCRIPTION_LENGTH:
        raise ValueError(f"简介最多 {MAX_DESCRIPTION_LENGTH} 字。")
    return text


def upload_seed(seed: str, *, author: str = "", description: str = "", opener=urllib.request.urlopen):
    decoded = decode_seed(seed)
    if not seed.startswith('【') or not decoded.get('seed_name'):
        raise ValueError('请用当前版本生成种子后上传')
    author = normalize_author(author)
    description = normalize_description(description)
    payload = {'seed': seed}
    if author or description:
        health = _request({'health': '1'}, opener=opener)
        if author and health.get('authorNames') is not True:
            raise RuntimeError('在线种子库暂未支持作者署名，带署名的种子尚未上传。')
        if description and health.get('descriptions') is not True:
            raise RuntimeError('在线种子库暂未支持简介，带简介的种子尚未上传。')
        if author:
            payload['author'] = author
        if description:
            payload['description'] = description
    result = _request(payload=payload, opener=opener)
    item = result.get('item', {})
    if not isinstance(item, dict) or item.get('name') != decoded['seed_name'] or not isinstance(item.get('id'), str):
        raise ValueError('种子库返回的种子名称不一致')
    if author and not result.get('duplicate') and item.get('author') != author:
        raise ValueError('种子库未确认保存作者署名。')
    if description and not result.get('duplicate') and item.get('description') != description:
        raise ValueError('种子库未确认保存简介。')
    return result


def search_seeds(name='', *, author='', opener=urllib.request.urlopen):
    name = name.strip()
    author = author.strip() if isinstance(author, str) else ''
    if len(name) > 10:
        raise ValueError('种子名称最多10个字')
    if len(author) > MAX_AUTHOR_LENGTH:
        raise ValueError(f'作者名称最多{MAX_AUTHOR_LENGTH}个字')
    query = {'name': name}
    if author:
        query['author'] = author
    result = _request(query, opener=opener)
    items = result.get('items')
    if not isinstance(items, list) or len(items) > 50:
        raise ValueError('种子库返回列表无效')
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get('name'), str) \
                or not 1 <= len(item['name']) <= 10 or not isinstance(item.get('id'), str):
            raise ValueError('种子库返回条目无效')
    return items, bool(result.get('truncated'))


def like_seed(identifier: str, *, client_id: str, unlike: bool = False, opener=urllib.request.urlopen) -> dict:
    payload = {
        'action': 'unlike' if unlike else 'like',
        'id': identifier,
        'clientId': client_id,
    }
    result = _request(payload=payload, opener=opener)
    if result.get('id') != identifier:
        raise ValueError('点赞返回的种子编号不一致')
    return {
        'id': identifier,
        'likes': max(0, int(result.get('likes') or 0)),
        'downloads': max(0, int(result.get('downloads') or 0)),
        'liked': bool(result.get('liked', not unlike)),
    }


def load_seed_likes(path) -> tuple[str, set[str]]:
    import secrets
    from pathlib import Path
    target = Path(path)
    client_id = ''
    liked: set[str] = set()
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            raw_cid = data.get('client_id', '')
            if isinstance(raw_cid, str) and re.fullmatch(r'[0-9a-zA-Z_-]{8,64}', raw_cid):
                client_id = raw_cid
            raw_liked = data.get('liked_ids', [])
            if isinstance(raw_liked, list):
                liked = {str(x) for x in raw_liked if isinstance(x, str) and re.fullmatch(r'[0-9a-f]{24}', x)}
    except Exception:
        pass
    if not client_id:
        client_id = secrets.token_hex(12)
        save_seed_likes(target, client_id, liked)
    return client_id, liked


def save_seed_likes(path, client_id: str, liked_ids: set[str]) -> None:
    from pathlib import Path
    try:
        Path(path).write_text(
            json.dumps({'client_id': client_id, 'liked_ids': sorted(liked_ids)}, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )
    except OSError:
        pass


def download_seed(identifier: str, *, opener=urllib.request.urlopen) -> str:
    result = _request({'id': identifier}, opener=opener)
    item = result.get('item')
    if not isinstance(item, dict) or item.get('id') != identifier:
        raise ValueError('下载的种子编号不一致')
    seed = item.get('seed')
    decoded = decode_seed(seed)
    if decoded.get('seed_name') != item.get('name'):
        raise ValueError('下载的种子名称不一致')
    return seed
