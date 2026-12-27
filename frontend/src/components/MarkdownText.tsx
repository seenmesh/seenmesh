import { memo } from "react";
import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

const plugins = [remarkGfm];
const defaults: Components = {
  a: ({ href, children, title }) => href ? <a href={href} title={title}>{children}</a> : <>{children}</>,
  table: ({ children }) => <div className="overflow-x-auto"><table>{children}</table></div>,
};

interface MarkdownTextProps {
  text: string;
  components?: Components;
  showHtmlExamples?: boolean;
}

export const MarkdownText = memo(function MarkdownText({ text, components, showHtmlExamples }: MarkdownTextProps) {
  return (
    <div className="markdown-text min-w-0 leading-relaxed">
      <Markdown remarkPlugins={plugins} components={{ ...defaults, ...components }} skipHtml={!showHtmlExamples}>
        {text}
      </Markdown>
    </div>
  );
});
