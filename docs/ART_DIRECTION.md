# 录屏画面与资产说明

## 主视觉

首页和拷问卡片共用 [scan.png](../frontend/assets/scan.png)。它由 OpenAI 内置 **imagegen** 工具以文生图模式生成。公开副本移除了含机构联系邮箱的 C2PA 来源凭证块，图像数据未改。该副本不再含可查验的内嵌签名。左侧暗部留给节目标题和按钮，右侧红光对应席位发言灯。切换页面、雪花和扫描线由前端代码实时绘制。全站不依赖远程字体或图像服务。

本次实际使用的完整提示词如下。

```text
Use case: stylized-concept. Asset type: high-end cinematic widescreen key art for an original clandestine AI interrogation game, a full-bleed website background, panoramic landscape 2:1. No titles, no text, no logos, no graphic interface.
A striking large close-up THREE QUARTER PROFILE of ONE androgynous adult synthetic human head and upper neck made from exquisitely detailed fine black titanium wire mesh, tiny points, etched glass and offset contour scanlines. It faces left towards the empty space. Its cheekbones, bridge of nose, lips and brow are legible in ivory light. A thin searing horizontal vermilion-red light scan plane across the eye line lights the points of the mesh like embers and bisects the head, subtle small rectangle fragments and signal dropouts at the back of the skull. Intense quiet expression, lightly closed eyes. Delicate concentric faint targeting arcs behind the head and drifting fine red digital particulate. Dramatic blacks, black shadows. Moody restrained charcoal film negative, dusty deep red atmosphere at right, silver white rim lighting, precise red detail, realistic high-end optical VFX render, crisp, evocative, mysterious and unsettling. 
Composition crucial: ALL of the main head entirely within the RIGHT HALF of the frame, face centered at x=74% y=48%, slightly cropped at crown and bottom neck, the whole profile including tip of nose to the right of x=52%. The left 48% stays very dark nearly pure matte black with slight red mist, faint grain and very few falling motes, for text added later by the designer. Cinematic sense of scale. No lettering anywhere, no words, no numbers, no sci-fi HUD labels, no additional faces, no helmet, no metal armor, no limbs, no colored lights other than red and soft ivory.
```

## 标识与字体

- [审讯室眼睛标识](../frontend/assets/iris.svg) 和界面线性图标为项目自绘的 SVG。
- 六家模型的标识来自 [LobeHub / lobe-icons](https://github.com/lobehub/lobe-icons)，随项目保留 [MIT 许可](../frontend/assets/marks/LICENSE)。标识用于说明节目参赛角色。各品牌名称和商标归各自权利人所有。
- 中文优先使用系统字体，英文编号和时间轴采用等宽字体。中文 Windows 建议保留微软雅黑。页面不下载字体。
- 首屏只公布阵容。名单顺序与本局座号无对应关系，真人标签固定为「特别模型（？？？）」。真名与席位映射在复盘台揭晓。

## 录制建议

1. 在打开大厅后再开始捕获浏览器窗口，避开命令行与地址栏中的首次控制链接。全屏按钮和 F11 都可用。顶部音效默认关闭。
2. 录制前将浏览器缩放调到 100%，建议用 16∶9 画面。调大配置里的每步间隔，为字幕和反应留白。
3. 实战时只捕获迷雾页。片尾再单独录制时间轴回看、窃听实录、事件来源、初投与 PK 裁决与原文验算。剪辑脚本的秒数是剪辑建议，素材事件保留 UTC 时间和序号。
4. 如需格式化过场完整动画，请检查系统的减少动态效果选项。避免把配置页凭据、第三方对话、剪贴板历史或未审核的供应商原始输出放进成片。
