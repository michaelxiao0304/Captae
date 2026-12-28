// 二维码（设置 › 手机的配对码、入群邀请）。单独一个文件：插件面板也用 parts/index.tsx，不想让它带上 uqr。
import { useMemo } from "react";
import { encode } from "uqr";

/** 二维码：uqr（MIT）算出模块，画成一条 SVG 路径。纠错 M 级，四周的空白由外面的白底留 */
export function Qr({ text, label }: { text: string; label: string }) {
  const q = useMemo(() => {
    const { data, size } = encode(text, { ecc: "M", border: 0 });
    let d = "";
    data.forEach((row, y) => {
      let x = 0;
      while (x < size) {
        if (!row[x]) {
          x++;
          continue;
        }
        // 一行里连着的黑块合成一段，路径短一点
        let w = 1;
        while (x + w < size && row[x + w]) w++;
        d += `M${x} ${y}h${w}v1h-${w}z`;
        x += w;
      }
    });
    return { d, size };
  }, [text]);
  return (
    <svg viewBox={`0 0 ${q.size} ${q.size}`} shapeRendering="crispEdges" role="img" aria-label={label}>
      <path d={q.d} fill="currentColor" />
    </svg>
  );
}
