// 加入用户交流群的弹窗：微信群、QQ 群两个二维码并排（微信群过期时只有 QQ 群）。什么时候弹、从哪里读，见 lib/community.ts。
// 弹窗、按钮是 affectUI 的（MIT）。动效只用弹窗自带的进退场（一辈子自动弹一次，偶尔从设置里打开：docs/MOTION.md 第 1.4 节「偶尔」、第 3 节 g），
// 二维码不另加动效；复制群号的图标用 IconSwap（100ms，配方 c7）。
import { Copy01Icon, Tick02Icon } from "@hugeicons/core-free-icons";
import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { lang, t } from "@/i18n";
import { copyText, errText, openUrl } from "@/lib/bridge";
import { closeCommunity, useCommunity, watchInvite, type Community } from "@/lib/community";
import { notify } from "@/lib/notify";
import { Icon, IconSwap } from "@/parts";
import { Qr } from "@/parts/Qr";
import "./community.css";

/** 「2027-01-02」→「1 月 2 日」。format.ts 的 dayLabel 是给过去的日子用的，将来的会说成「今天」 */
function day(s: string): string {
  const [y, m, d] = s.split("-").map(Number);
  return lang().startsWith("zh") ? `${m} 月 ${d} 日` : new Intl.DateTimeFormat(lang(), { month: "short", day: "numeric" }).format(new Date(y, m - 1, d));
}

export function CommunityHost() {
  const now = useCommunity();
  useEffect(watchInvite, []);
  // 关的时候内容留着，退场动画里不跳
  const [info, setInfo] = useState<Community | null>(now);
  useEffect(() => {
    if (now) setInfo(now);
  }, [now]);
  const { wechat, qq } = now ?? info ?? { wechat: null, qq: null };
  return (
    <Dialog
      className="cp"
      open={!!now}
      onOpenChange={(o) => !o && closeCommunity()}
      size="md"
      title={t("加入 Captae 用户交流群")}
      description={t("有问题、有建议，或者想看看别人怎么用，都可以来群里聊。")}
      closeLabel={t("关闭")}
      footer={
        <>
          {qq && (
            <Button variant="secondary" className="cp-pill" onClick={() => openUrl(qq.url).catch((e) => notify(t("没有打开网页"), errText(e)))}>
              {t("打开 QQ 加群")}
            </Button>
          )}
          <Button className="cp-pill" data-autofocus onClick={closeCommunity}>
            {t("知道了")}
          </Button>
        </>
      }
    >
      <div className="cp-comm">
        {wechat && (
          <Group name={t("微信群")} url={wechat.url} label={t("微信群的二维码")}>
            <span>{t("用微信扫一扫")}</span>
            <span>{t("{date}前有效", { date: day(wechat.until) })}</span>
          </Group>
        )}
        {qq && (
          <Group name={t("QQ 群")} url={qq.url} label={t("QQ 群的二维码")}>
            <span>{t("用 QQ 扫一扫，或者搜群号")}</span>
            <GroupNumber n={qq.number} />
          </Group>
        )}
      </div>
      <p className="cp-comm-more">{t("以后可以在「设置 › 关于 Captae」里找到它们。")}</p>
    </Dialog>
  );
}

function Group({ name, url, label, children }: { name: string; url: string; label: string; children: ReactNode }) {
  return (
    <section>
      <div className="qr">
        <Qr text={url} label={label} />
      </div>
      <b>{name}</b>
      <small>{children}</small>
    </section>
  );
}

/** 群号，点一下复制 */
function GroupNumber({ n }: { n: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1600);
    return () => window.clearTimeout(timer);
  }, [copied]);
  return (
    <button
      type="button"
      className="num"
      aria-label={copied ? t("已复制") : t("复制群号{n}", { n })}
      onClick={() =>
        copyText(n)
          .then(() => setCopied(true))
          .catch((e) => notify(t("没有复制"), errText(e)))
      }
    >
      {n}
      <IconSwap k={copied ? "done" : "copy"}>
        <Icon icon={copied ? Tick02Icon : Copy01Icon} size={13} />
      </IconSwap>
    </button>
  );
}
