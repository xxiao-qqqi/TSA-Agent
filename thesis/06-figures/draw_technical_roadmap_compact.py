from pathlib import Path
from html import escape
from PIL import Image, ImageDraw, ImageFont
import math,sys,os
from functools import lru_cache

ROOT=Path(__file__).resolve().parent
proposal_mode='--proposal-stage' in sys.argv
W,H,S=1500,1300,2
im=Image.new('RGB',(W*S,H*S),'white');d=ImageDraw.Draw(im)
parts=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}"><rect width="100%" height="100%" fill="white"/>']
blue='#294c68';edge='#a5b6c2';ink='#243b4b';teal='#286865'

@lru_cache(maxsize=None)
def load_font(size,bold=False):
 candidates=[os.environ.get('TSA_FONT_BOLD' if bold else 'TSA_FONT_REGULAR'),
  'C:/Windows/Fonts/msyhbd.ttc' if bold else 'C:/Windows/Fonts/msyh.ttc',
  '/System/Library/Fonts/PingFang.ttc',
  '/System/Library/Fonts/Supplemental/Songti.ttc',
  '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']
 for candidate in candidates:
  if candidate and Path(candidate).is_file():
   return ImageFont.truetype(candidate,size*S)
 raise RuntimeError('No Chinese font found; set TSA_FONT_REGULAR and TSA_FONT_BOLD to font files.')
def box(x,y,w,h,fill='#f6f8fa',stroke=edge):
 d.rounded_rectangle((x*S,y*S,(x+w)*S,(y+h)*S),radius=8*S,fill=fill,outline=stroke,width=2*S)
 parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
def text(x,y,s,size=29,b=False,color=ink,center=False):
 f=load_font(size,b)
 if center:x-=d.textlength(s,font=f)/(2*S)
 d.text((x*S,y*S),s,font=f,fill=color,anchor='lt')
 parts.append(f'<text x="{x}" y="{y}" dominant-baseline="text-before-edge" font-family="Microsoft YaHei, sans-serif" font-size="{size}" font-weight="{700 if b else 400}" fill="{color}">{escape(s)}</text>')
def arrow(points,color=blue,dash=False):
 for a,b in zip(points,points[1:]):
  if dash:
   length=math.dist(a,b)
   for t in range(0,int(length),15):
    t2=min(t+9,length);d.line(tuple(v*S for v in (a[0]+(b[0]-a[0])*t/length,a[1]+(b[1]-a[1])*t/length,a[0]+(b[0]-a[0])*t2/length,a[1]+(b[1]-a[1])*t2/length)),fill=color,width=3*S)
  else:d.line((a[0]*S,a[1]*S,b[0]*S,b[1]*S),fill=color,width=3*S)
 a,b=points[-2:];angle=math.atan2(b[1]-a[1],b[0]-a[0]);tri=[b,(b[0]-11*math.cos(angle-.45),b[1]-11*math.sin(angle-.45)),(b[0]-11*math.cos(angle+.45),b[1]-11*math.sin(angle+.45))]
 d.polygon([(x*S,y*S) for x,y in tri],fill=color)
 parts.append('<polyline points="'+' '.join(f'{x},{y}' for x,y in points)+f'" fill="none" stroke="{color}" stroke-width="3"'+(' stroke-dasharray="9 6"' if dash else '')+'/>')
 parts.append('<polygon points="'+' '.join(f'{x},{y}' for x,y in tri)+f'" fill="{color}"/>')
def side(y,h,name,methods):
 box(15,y,165,h,'#eaf0f5');text(97,y+h/2-17,name,31,True,blue,True)
 box(1320,y,165,h,'#f4f6f8')
 for i,s in enumerate(methods):text(1402,y+h/2-len(methods)*21+i*42,s,27,False,ink,True)

text(750,12,'面向供应链风险识别的 TSA-Agent 技术路线',37,True,blue,True)
for x,w,s in [(15,165,'研究思路'),(205,1090,'研究内容'),(1320,165,'研究方法')]:
 box(x,73,w,53,blue,blue);text(x+w/2,86,s,29,True,'white',True)

side(147,151,'提出问题',['文献研究','任务界定'])
box(205,147,1090,151)
text(228,165,'供应链风险任务：集中与依赖变化、履约与合规线索',31,True,blue)
text(228,211,'核心难点：结构割裂（RQ1）／时间错配（RQ2）／证据不足（RQ3）',28)
text(228,254,'任务边界：依据公开披露识别风险线索，结论必须有证据支持',28)

side(322,170,'分析问题',['数据治理','标注复核'])
box(205,322,1090,170)
text(228,340,'多源数据：年报＋相关公告＋财务指标＋供应链记录',31,True,blue)
text(228,386,'证据组织：清洗去重 → 企业／年度关联 → 章节、来源与发布日期',28)
text(228,431,'样本与题集：11家企业试点 → 扩展企业与年份 → 标注及数据集划分' if proposal_mode else '题集构建：种子题筛选 → 风险题人工复核 → 开发集／测试集划分',28)

side(516,465,'解决问题',['结构感知','混合检索','智能体协作','证据核验'])
box(205,516,1090,465,'white')
for y,title,detail in [
 (536,'RQ1　结构感知证据索引','章节切块＋企业／年度／类型元数据，保留指标口径与出处'),
 (656,'RQ2　时效感知混合检索','时间约束 → BM25＋向量召回 → 跨期证据覆盖与时效重排'),
 (776,'RQ3　多智能体风险分析与核验','财务／公告／供应链／年报专家 → 风险线索生成 → 证据核验')]:
 box(228,y,1025,91,'#eef5f4' if y==776 else '#f2f6f9')
 text(248,y+12,title,30,True,teal if y==776 else blue)
 text(248,y+54,detail,27)
for ya,yb in [(627,653),(747,773)]:arrow([(740,ya),(740,yb)])
arrow([(740,868),(740,894)])
box(228,898,1025,62,'#eaf3f0')
text(740,915,'输出：风险类型＋线索＋年度＋证据引用＋判断限制',29,True,teal,True)
arrow([(1255,824),(1275,824),(1275,701),(1255,701)],teal,True)
text(1000,873,'不通过：有限补查',24,True,teal)

side(1005,231,'验证总结',['对照消融','独立评测','案例分析'])
box(205,1005,1090,231)
text(228,1023,'实验设计：基础RAG逐级对照＋单智能体对照＋关键模块消融',29,True,blue)
text(228,1070,'评价指标：风险识别F1、证据召回、事实一致性、时间错配与成本',28)
text(228,1116,'质量复核：统一独立评测＋人工复核＋典型案例与失败分析',28)
text(228,1162,'预期成果：TSA-Agent方法与原型、风险评测资料、实验结论与论文',28)
for ya,yb in [(298,322),(492,516),(981,1005)]:
 for x in [97,750,1402]:arrow([(x,ya+2),(x,yb-3)],'#829baa')
text(20,1260,'注：图示为开题研究方案；虚线表示核验失败后的证据补查，证据不足时明确提示。',25,color='#566b79')
parts.append('</svg>')
stem=ROOT/('fig_06_technical_roadmap_proposal' if proposal_mode else 'fig_05_technical_roadmap_compact')
im.save(stem.with_suffix('.png'),dpi=(450,450))
stem.with_suffix('.svg').write_text('\n'.join(parts),encoding='utf-8')
im.save(stem.with_suffix('.pdf'),'PDF',resolution=240)
im.resize((1200,1040),Image.Resampling.LANCZOS).save(ROOT/(stem.name+'_preview.png'))
print(stem)
