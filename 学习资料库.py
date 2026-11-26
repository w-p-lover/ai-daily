import ctypes
from collections import Counter, defaultdict
from html import escape, unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
import os
from pathlib import Path
import re
from string import Template
import sys
from urllib.parse import parse_qs, quote, unquote, urlsplit
from urllib.request import urlopen
import webbrowser


HERE = Path(__file__).resolve().parent
PACKAGES = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'ProjectLibrary' / 'packages'
sys.path.insert(0, str(PACKAGES))

BASES = {
    'plan': ('执行计划', HERE / 'docs'),
    'damai': ('大麦', Path('D:/IdeaProjects/damai')),
    'ai': ('AI 项目', Path('D:/IdeaProjects/java-interview-rag')),
    'blog': ('Blog（历史）', Path('D:/IdeaProjects/blog/blog-springboot/docs')),
    'interview': ('基础八股', Path.home() / 'Documents/八股问答/docs'),
}
PLAN = 'plan/08-双项目开发与学习执行计划.md'
PINNED = {
    PLAN: '双项目执行计划',
    'damai/docs/12-项目学习/01-业务全貌与V1下单.md': '大麦 · 从这里开始',
    'damai/docs/00-项目总览/02-当前进度与学习记录.md': '大麦 · 当前接续',
    'ai/docs/08-项目技术栈与功能总结.md': 'AI 项目全貌',
    'ai/docs/12-项目系统学习/24-模型工具参数请求作用域与改期确认.md': 'Agent 与工具调用',
}
IMAGE_TYPES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif'}
PORT = 8768
HOST = f'127.0.0.1:{PORT}'
HOME = f'http://{HOST}'


def clean_name(value):
    return re.sub(r'^\d{2}-', '', value)


def inventory():
    documents = {}
    for source, (_, root) in BASES.items():
        if source == 'plan':
            paths = [root / PLAN.split('/', 1)[1],
                     *root.joinpath('99-归档记录').glob('*.md')]
        elif source == 'ai':
            paths = [*root.joinpath('docs').rglob('*.md'),
                     *root.joinpath('learning-packs/interview-guide').rglob('*.md'),
                     root / 'evaluation/README.md']
        elif source == 'damai':
            paths = [root / 'README.md', *root.joinpath('docs').rglob('*.md')]
        else:
            paths = root.rglob('*.md')

        resolved_root = root.resolve()
        for path in sorted(paths):
            relative = path.relative_to(root)
            if any(part.startswith('.') or part == 'superpowers'
                   or (source != 'plan' and part.startswith(('90-', '99-')))
                   for part in relative.parts):
                continue
            if path.is_file() and path.resolve().is_relative_to(resolved_root):
                documents[f'{source}/{relative.as_posix()}'] = path.resolve()
    return documents


def doc_url(key, fragment=''):
    return '/?doc=' + quote(key, safe='') + ('#' + quote(fragment) if fragment else '')


def local_target(value, origin):
    value = unquote(value).replace('\\', '/')
    if value.lower().startswith('file:///'):
        value = value[8:]
    value = re.sub(r'(?i)(\.md):\d+$', r'\1', value)
    path = Path(value)
    if Path(value).drive and not path.is_absolute():
        return None
    return (origin.parent / path).resolve()


def render_document(origin, reverse):
    from mistune import HTMLRenderer, create_markdown

    headings = []
    slug_counts = Counter()

    class DocumentRenderer(HTMLRenderer):
        def heading(self, text, level, **attrs):
            label = unescape(re.sub(r'<[^>]+>', '', text))
            slug = re.sub(r'[^\w\s-]', '', label.lower()).strip().replace(' ', '-') or '章节'
            count = slug_counts[slug]
            slug_counts[slug] += 1
            anchor = f'{slug}-{count}' if count else slug
            if level == 2:
                headings.append((anchor, label))
            return super().heading(text, level, id=escape(anchor, quote=True))

        def link(self, text, url, title=None):
            if url.startswith(('#', 'https://', 'http://', 'mailto:')):
                return super().link(text, url, title)
            name, _, fragment = url.partition('#')
            destination = reverse.get(local_target(name, origin))
            if destination:
                return super().link(text, doc_url(destination, unquote(fragment)), title)
            return f'<span class="unlinked" title="此目标未收录在资料库">{text}</span>'

        def image(self, text, url, title=None):
            path = local_target(url, origin)
            if path and path.suffix.lower() in IMAGE_TYPES:
                for key, (_, root) in BASES.items():
                    resolved_root = root.resolve()
                    if path.is_file() and path.is_relative_to(resolved_root):
                        relative = path.relative_to(resolved_root).as_posix()
                        return super().image(text, '/image?path=' + quote(f'{key}/{relative}', safe=''), title)
            return f'<span class="unlinked">{text}</span>'

        def block_html(self, html):
            markup = html.strip()
            if re.fullmatch(r'<details>\s*<summary>[^<>]*</summary>', markup):
                return markup + '\n'
            if markup == '</details>':
                return markup + '\n'
            return super().block_html(html)

    markdown = create_markdown(renderer=DocumentRenderer(escape=True), plugins=['table', 'task_lists', 'strikethrough'])
    return markdown(origin.read_text(encoding='utf-8-sig')), headings


def folder(label, children, opened=False):
    return f'<details{" open" if opened else ""}><summary>{escape(label)}</summary>{children}</details>'


def directory(documents, active):
    def entry(key, label):
        current = ' aria-current="page"' if key == active else ''
        return f'<a class="doc-link" href="{doc_url(key)}"{current}><span>{escape(label)}</span></a>'

    pinned = ''.join(entry(key, label) for key, label in PINNED.items() if key in documents)
    result = [f'<div class="quick"><span class="group-label">常用</span>{pinned}</div>']
    for source, (label, _) in BASES.items():
        if source == 'plan':
            continue
        categories = defaultdict(list)
        for key, path in documents.items():
            if not key.startswith(source + '/'):
                continue
            parts = key.split('/')[1:]
            if source in ('ai', 'damai') and parts[0] == 'docs':
                parts = parts[1:]
            category = parts[0] if len(parts) > 1 else ''
            title = clean_name(path.stem)
            if source == 'damai' and path.name == 'README.md':
                title = '上游项目介绍' if len(parts) == 1 and path.parent == BASES[source][1] else '开发学习入口'
            categories[category].append((key, title))

        children = []
        for category, entries in categories.items():
            links = ''.join(entry(key, title) for key, title in entries)
            if category:
                title = {'learning-packs': '面试专题', 'evaluation': '本地演示'}.get(category, clean_name(category))
                children.append(folder(title, links, any(key == active for key, _ in entries)))
            else:
                children.insert(0, links)
        if children:
            result.append(folder(label, ''.join(children), active.startswith(source + '/')))
    return ''.join(result)


class LibraryHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def reply(self, data, content_type, status=200):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get('Host') not in (HOST, f'localhost:{PORT}'):
            self.send_error(403)
            return
        request = urlsplit(self.path)
        query = parse_qs(request.query)
        if request.path == '/health':
            self.reply(b'project-library', 'text/plain')
            return
        if request.path == '/image':
            key, _, relative = query.get('path', [''])[0].partition('/')
            if key in BASES:
                root = BASES[key][1].resolve()
                path = (root / relative).resolve()
                if path.is_relative_to(root) and path.suffix.lower() in IMAGE_TYPES and path.is_file():
                    self.reply(path.read_bytes(), mimetypes.guess_type(path)[0] or 'application/octet-stream')
                    return
            self.send_error(404)
            return
        if request.path != '/':
            self.send_error(404)
            return

        documents = inventory()
        active = query.get('doc', [PLAN])[0]
        origin = documents.get(active)
        status = 200
        breadcrumbs = '资料库'
        page_title = '项目资料库'
        outline = ''
        if origin:
            try:
                body, headings = render_document(origin, {path: key for key, path in documents.items()})
                breadcrumbs = BASES[active.split('/', 1)[0]][0]
                page_title = clean_name(origin.stem) + ' · 项目资料库'
                outline = ''.join(f'<a href="#{quote(anchor)}">{escape(label)}</a>' for anchor, label in headings)
            except (OSError, UnicodeError):
                body = '<h1>这篇资料暂时无法读取</h1><p>检查文件是否仍在原目录，或从左侧选择其他文档。</p>'
                status = 422
        else:
            body = '<h1>目录中没有这篇资料</h1><p>试试左侧目录或按标题搜索。</p>'
            status = 404
        template = Template((HERE / '学习资料库.html').read_text(encoding='utf-8'))
        page = template.substitute(title=escape(page_title), breadcrumbs=escape(breadcrumbs),
                                   directory=directory(documents, active), body=body, outline=outline,
                                   outline_hidden='' if outline else 'hidden')
        self.reply(page.encode('utf-8'), 'text/html; charset=utf-8', status)


def start():
    try:
        import mistune
    except ImportError:
        ctypes.windll.user32.MessageBoxW(None, '缺少 Markdown 阅读组件。安装方法见 ai日报 的 README。', '项目资料库', 0x10)
        return
    try:
        server = ThreadingHTTPServer(('127.0.0.1', PORT), LibraryHandler)
    except OSError:
        try:
            with urlopen(HOME + '/health', timeout=2) as response:
                if response.read() == b'project-library':
                    webbrowser.open_new_tab(HOME)
                    return
        except OSError:
            pass
        ctypes.windll.user32.MessageBoxW(None, f'本机端口 {PORT} 正被其他程序使用。', '项目资料库', 0x10)
        return

    with server:
        if '--serve-only' not in sys.argv:
            webbrowser.open_new_tab(HOME)
        server.serve_forever()


if __name__ == '__main__':
    start()
