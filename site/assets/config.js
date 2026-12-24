// 站点配置：部署前请把 Lil-Choiceness 等占位符替换成真实信息。
// 这个文件也会随仓库公开；不要在这里写任何密钥。
window.SITE_CONFIG = {
  projectName: "作业倒计时",
  // 团队/学校信息（可选，展示在页脚/关于；留空则不显示）
  team: "",
  school: "",
  // 公共仓库地址（公开可核验）
  repoUrl: "https://github.com/Lil-Choiceness/chaoxing-countdown",
  issuesUrl: "https://github.com/Lil-Choiceness/chaoxing-countdown/issues",
  // 下载文件信息（发新版时更新；文件名保持不变，/api/dl 会 302 到固定路径）
  windows: {
    version: "1.2.0",
    size: "42.7 MB",
    sha256: "720A1D50AD0B39E76739E30670699D467CADF51C78B8C748802B8254D28D60FE",
    requirement: "Windows 10 2004 / Windows 11（64 位）",
    file: "chaoxing-countdown-win64.exe",
    note: "单文件 exe，内置 MiSans 字体与许可文档；下载后双击即可运行，无需安装。"
  },
  android: {
    version: "0.2.0",
    size: "8.0 MB",
    sha256: "7ECAC727A0C1BA930241018F94FE2A6E822C09A5442E2FD5B71A159E15D03F01",
    requirement: "Android 8.0+（minSdk 26）",
    file: "chaoxing-countdown-android.apk",
    note: "原生 Android 客户端（Kotlin + Jetpack Compose），支持学习通同步、作业提醒。"
  },
  defaultChannel: "direct",
  // 渠道标签：落地页 ?ch=xxx 对应的中文名；可在推广时自行增加（字母/数字/下划线）
  channels: {
    wechat_group: "微信群",
    qq_group: "QQ 群",
    class_group: "班级群",
    moments: "朋友圈",
    campus: "校园推广",
    poster: "海报 / 二维码",
    xiaohongshu: "小红书",
    bilibili: "B 站",
    douyin: "抖音",
    friend: "好友私发",
    github: "GitHub",
    direct: "直接访问",
    other: "其他"
  }
};
