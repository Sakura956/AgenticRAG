/**
 * Markdown 渲染：答案正文渲染 + 代码高亮 + 引用编号锚点。
 *
 * 安全约定：禁用原始 HTML（html: false），所有文本经 markdown-it 转义后再渲染，
 * 避免模型输出被当作 HTML 执行。
 */
import MarkdownIt from 'markdown-it'
import hljs from 'highlight.js/lib/common'

import 'highlight.js/styles/github.css'

const md = new MarkdownIt({
  html: false,
  linkify: true,
  // 模型输出常依赖单个换行分段，按 GFM 习惯换行即 <br>
  breaks: true,
  highlight(code, lang): string {
    if (lang && hljs.getLanguage(lang)) {
      try {
        const highlighted = hljs.highlight(code, {
          language: lang,
          ignoreIllegals: true,
        }).value
        return `<pre class="hljs"><code class="language-${md.utils.escapeHtml(lang)}">${highlighted}</code></pre>`
      } catch {
        // 高亮失败时退回纯文本转义
      }
    }
    return `<pre class="hljs"><code>${md.utils.escapeHtml(code)}</code></pre>`
  },
})

// 引用编号 [1] → 可点击锚点；只改 text token，代码块 / 行内代码不受影响
md.renderer.rules.text = (tokens, idx) => {
  const escaped = md.utils.escapeHtml(tokens[idx].content)
  return escaped.replace(
    /\[(\d+)\]/g,
    '<a href="#" class="citation-ref" data-source-index="$1">[$1]</a>',
  )
}

// 外链新窗口打开，避免离开对话页
md.renderer.rules.link_open = (tokens, idx, options, _env, self) => {
  tokens[idx].attrSet('target', '_blank')
  tokens[idx].attrSet('rel', 'noopener noreferrer')
  return self.renderToken(tokens, idx, options)
}

/** 把 Markdown 文本渲染为 HTML。 */
export function renderMarkdown(text: string): string {
  if (!text) return ''
  return md.render(text)
}
