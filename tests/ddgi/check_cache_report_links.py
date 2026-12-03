"""Check local report assets without browser automation."""
from pathlib import Path
from html.parser import HTMLParser
import sys
class Links(HTMLParser):
 def __init__(self):super().__init__();self.links=[]
 def handle_starttag(self,tag,attrs):
  self.links.extend(v for k,v in attrs if k in ('src','href'))
for directory in sys.argv[1:]:
 root=Path(directory);p=Links();p.feed((root/'report.html').read_text(encoding='utf-8'))
 missing=[x for x in p.links if not x.startswith(('http','#')) and not (root/x).exists()]
 assert not missing,missing
 print(root.name,len(p.links),'local links verified')
