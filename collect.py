"""Собирает посты открытого канала с меткой #чираг в posts.json, картинки кладёт в pics/.

python3 collect.py        последние страницы канала
python3 collect.py all    весь канал: находит и старые посты, которым метку поставили позже
"""
import html, io, json, re, sys, time, urllib.request
from pathlib import Path
from PIL import Image

CHANNEL, TAG, KEEP = 'caucasusproject', 'чираг', 60
ROOT = Path(__file__).resolve().parent
EMOJI = re.compile('[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3]')
TAGGED = re.compile(rf'(?<![\w#])#{TAG}(?!\w)', re.I)
SIGN = re.compile(r'(чираг|chirag)[.!]?', re.I)


def get(url, most):
    ask = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; posts-collector)'})
    for n in range(3):
        try:
            with urllib.request.urlopen(ask, timeout=30) as r:
                data = r.read(most + 1)
            if len(data) > most:
                raise ValueError('слишком большой ответ')
            return data
        except OSError:
            if n == 2:
                raise
            time.sleep(5 * (n + 1))


def links(body):
    """Ссылки внутри текста: [слова, адрес]. Метки и простые адреса пропускает."""
    out = []
    for url, words in re.findall(r'<a [^>]*?href="(https://[^"]+)"[^>]*>(.*?)</a>', body, re.S):
        url, words = html.unescape(url), html.unescape(re.sub(r'<[^>]+>', '', re.sub(r'<br\s*/?>', ' ', words)))
        words = re.sub(r'\s+', ' ', EMOJI.sub('', words)).strip()
        if len(words) > 1 and not words.startswith('#') and len(url) <= 500:
            out.append([words, url])
    return out


def messages(page):
    """Посты со страницы канала: номер, дата, текст, адрес первой картинки."""
    out = []
    for part in page.split('tgme_widget_message_wrap')[1:]:
        num = re.search(rf'data-post="{CHANNEL}/(\d+)"', part)
        if not num:
            continue
        body = re.search(r'<div class="tgme_widget_message_text js-message_text"[^>]*>(.*?)</div>', part, re.S)
        when = re.search(r'<time[^>]*datetime="(\d{4}-\d\d-\d\d)[^"]*"[^>]*class="time"', part) or re.search(r'<time[^>]*datetime="(\d{4}-\d\d-\d\d)', part)
        pic = re.search(r"tgme_widget_message_photo_wrap[^>]*background-image:url\('(https://[\w.-]+\.telesco\.pe/[^']+)'\)", part)
        text = html.unescape(re.sub(r'<[^>]+>', '', re.sub(r'<br\s*/?>', '\n', body[1]))) if body else ''
        out.append({'id': int(num[1]), 'date': when and when[1], 'raw': text, 'links': links(body[1]) if body else [], 'pic': pic and pic[1]})
    return out


def shape(m):
    """Превращает пост в заголовок, абзацы и источник. Метки, значки и подпись канала убирает."""
    text = re.sub(r'(?<!\w)#\w+', '', EMOJI.sub('', m['raw'])).replace('\u200b', '').replace('\r', '')
    parts = [re.sub(r'[ \t\u00a0]+', ' ', '\n'.join(s.strip() for s in p.split('\n'))).strip() for p in re.split(r'\n\s*\n', text)]
    parts = [p for p in parts if p]
    while parts and SIGN.fullmatch(parts[-1]):
        parts.pop()
    if parts:
        rows = parts[-1].split('\n')
        while rows and SIGN.fullmatch(rows[-1].strip()):
            rows.pop()
        parts[-1] = '\n'.join(rows)
    if parts and SIGN.fullmatch(parts[0]):
        parts.pop(0)
    parts = [p for p in parts if p]
    if not parts:
        return None
    source = ''
    for i, p in enumerate(parts):
        found = re.match(r'Источники?\s*(?::|\n|$)\s*', p)
        if i and found:
            source, parts = ' '.join([p[found.end():], *parts[i + 1:]]).replace('\n', ' ').strip(), parts[:i]
            break
    first = parts[0].replace('\n', ' ')
    if len(first) <= 160:
        title, body = first, parts[1:]
    else:
        lead, body = re.match(r'.{15,140}?[.!?…][»")]?(?=\s)', first), parts
        title = lead[0] if lead else first[:90].rsplit(' ', 1)[0] + '…'
    out = {'id': str(m['id']), 'date': m['date'], 'title': title, 'text': body}
    if source:
        out['source'] = source[:1000]
    whole = ' '.join([title, *body, source]).replace('\n', ' ')
    found = [q for q in m['links'] if q[0] in whole][:10]
    if found:
        out['links'] = found
    return out


def picture(url, name):
    file = ROOT / 'pics' / name
    if file.exists():
        return True
    try:
        img = Image.open(io.BytesIO(get(url, 15_000_000)))
        img = img.convert('RGB')
        img.thumbnail((800, 1000))
        file.parent.mkdir(exist_ok=True)
        img.save(file, 'WEBP', quality=80, method=6)
        return True
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        print('картинка', name, 'не скачалась:', e)
        return False


def main():
    whole = 'all' in sys.argv[1:]
    file = ROOT / 'posts.json'
    old = {p['id']: p for p in (json.loads(file.read_text('utf8')) if file.exists() else [])}
    seen, before = {}, None
    for _ in range(300 if whole else 4):
        found = messages(get(f'https://t.me/s/{CHANNEL}' + (f'?before={before}' if before else ''), 5_000_000).decode('utf8'))
        fresh = [m for m in found if m['id'] not in seen]
        if not fresh:
            break
        seen.update((m['id'], m) for m in fresh)
        before = min(seen)
        if before <= 1:
            break
        time.sleep(1)
    if not seen:
        sys.exit('На странице канала не нашлось ни одного поста: она изменилась или закрыта. Прежние посты оставлены.')
    # что не просматривали в этот раз, остаётся; у просмотренных всё решает метка
    keep = {k: p for k, p in old.items() if int(k) < min(seen)}
    for m in seen.values():
        if not (TAGGED.search(m['raw']) and m['date']):
            continue
        p = shape(m)
        if not p:
            print('пост', m['id'], 'с меткой, но без текста: пропущен')
            continue
        if m['pic']:
            name = f"{m['id']}.webp"
            if picture(m['pic'], name):
                p['pic'] = name
        keep[p['id']] = p
    posts = sorted(keep.values(), key=lambda p: -int(p['id']))[:KEEP]
    file.write_text(json.dumps(posts, ensure_ascii=False, indent=1) + '\n', 'utf8')
    used = {p.get('pic') for p in posts}
    for f in (ROOT / 'pics').glob('*.webp'):
        if f.name not in used:
            f.unlink()
    print(f'просмотрено {len(seen)}, с меткой {len(posts)}')


if __name__ == '__main__':
    main()
