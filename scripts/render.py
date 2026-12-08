"""Rebuild the standalone reading edition from the versioned source."""

from pathlib import Path
import re
import markdown

docs = Path(__file__).resolve().parents[1] / "docs"
source = docs / "design-v0.2.md"
content = markdown.markdown(source.read_text(), extensions=["tables", "fenced_code"])
nav = []


def section(m):
    label = m[1]
    key = "s" + str(len(nav))
    nav.append(f'<a href="#{key}">{label}</a>')
    return f'<h2 id="{key}">{label}</h2>'


body = re.sub("<h2>(.*?)</h2>", section, content)
body = body.replace("<table>", '<div class="scroll"><table>').replace(
    "</table>", "</table></div>"
)
assert len(nav) == 9 and "面试" not in body
page = (
    """<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>VisionLab · 设计与开发日志 0.2</title>
<style>
:root{--ink:#152b36;--accent:#006c61;--rule:#ccd8d6}
*{box-sizing:border-box}body{margin:auto;color:var(--ink);background:#fbfcf9;font:16px/1.85 system-ui,sans-serif;display:grid;grid-template-columns:254px minmax(0,1fr);max-width:1380px}
nav{position:sticky;top:0;height:100vh;overflow:auto;border-right:1px solid var(--rule);padding:44px 20px}
nav b{font-size:24px;letter-spacing:-1px}nav p{color:var(--accent);font:12px monospace;margin-bottom:28px}
a{color:var(--accent);text-underline-offset:4px}nav a,button{display:block;font-size:14px;text-decoration:none;padding:9px 6px;color:inherit}
nav a:hover,nav a.active{background:#daeee7;color:#005849}button{cursor:pointer;background:none;border:1px solid var(--rule);margin-top:30px;border-radius:6px;padding:6px 16px}
main{padding:44px clamp(18px,5vw,84px) 120px;min-width:0;overflow-wrap:anywhere}
h1{font-size:clamp(28px,3.5vw,46px);line-height:1.32;letter-spacing:-1px;margin:0 0 24px}h1+p{font-size:14px;color:#516972}h1+p+p{border-left:4px solid var(--accent);padding:16px 22px;background:#eaf4ee}
h2{margin:64px 0 24px;padding-top:20px;border-top:2px solid var(--accent);color:#00584f;font-size:27px;line-height:1.5}h3{margin-top:36px;font-size:20px}
li+li{margin-top:8px}ul,ol{padding-left:1.5em}.scroll,pre{overflow:auto}table{border-collapse:collapse;min-width:610px;width:100%;font-size:14px;line-height:1.65}th,td{text-align:left;vertical-align:top;padding:12px;border-bottom:1px solid var(--rule)}th{background:#143b41;color:white}tr:nth-child(even){background:#eef4f0}pre{padding:20px;background:#102c38;color:#daf5e8;border-radius:8px;font-size:14px}
@media(max-width:850px){body{display:block}nav{position:static;height:auto;padding:20px}nav a{display:inline-block;font-size:13px}nav p,button{margin:8px 0}main{padding-top:15px}}
@media print{nav{display:none}body,main{display:block;background:white;padding:0;font-size:10pt}h2,h3{break-after:avoid}tr,pre{break-inside:avoid}table{min-width:0;font-size:9pt}pre{white-space:pre-wrap}th,pre{color:#111;background:#eee}.scroll{overflow:visible}}
</style><nav><b>VisionLab</b><p>ENGINEERING LOG / 0.2</p>"""
    + "".join(nav)
    + """
<button onclick="print()">打印或保存 PDF</button></nav><main>"""
    + body
    + """</main>
<script>const links=[...document.querySelectorAll('nav a')];function mark(){let h=[...document.querySelectorAll('h2')].filter(el=>el.getBoundingClientRect().top<140).pop();links.forEach(a=>a.classList.toggle('active',!!h&&a.hash==='#'+h.id))}addEventListener('scroll',mark);mark()</script></html>"""
)
source.with_suffix(".html").write_text(page)
