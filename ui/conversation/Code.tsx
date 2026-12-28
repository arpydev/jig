import { useEffect, useState, type CSSProperties } from 'react';
import { createHighlighterCore, type ThemedToken } from 'shiki/core';
import { createJavaScriptRegexEngine } from 'shiki/engine/javascript';
import classes from './Conversation.module.css';

const LANGUAGES = {
  bash: () => import('shiki/langs/bash.mjs'),
  css: () => import('shiki/langs/css.mjs'),
  diff: () => import('shiki/langs/diff.mjs'),
  html: () => import('shiki/langs/html.mjs'),
  json: () => import('shiki/langs/json.mjs'),
  markdown: () => import('shiki/langs/markdown.mjs'),
  python: () => import('shiki/langs/python.mjs'),
  rust: () => import('shiki/langs/rust.mjs'),
  toml: () => import('shiki/langs/toml.mjs'),
  tsx: () => import('shiki/langs/tsx.mjs'),
  yaml: () => import('shiki/langs/yaml.mjs'),
};

type Language = keyof typeof LANGUAGES;

const ALIASES: Record<string, Language> = {
  sh: 'bash',
  shell: 'bash',
  js: 'tsx',
  javascript: 'tsx',
  jsx: 'tsx',
  ts: 'tsx',
  typescript: 'tsx',
  md: 'markdown',
  py: 'python',
  rs: 'rust',
  yml: 'yaml',
};

const THEMES = { light: 'github-light-high-contrast', dark: 'github-dark-high-contrast' };

let highlighter: ReturnType<typeof createHighlighterCore> | undefined;

const started = () =>
  (highlighter ??= createHighlighterCore({
    themes: [
      import('shiki/themes/github-light-high-contrast.mjs'),
      import('shiki/themes/github-dark-high-contrast.mjs'),
    ],
    langs: [],
    engine: createJavaScriptRegexEngine({ forgiving: true }),
  }));

const languageOf = (name = '') => {
  const found = ALIASES[name] ?? name;
  return Object.hasOwn(LANGUAGES, found) ? (found as Language) : undefined;
};

const tokensOf = async (text: string, language: Language) => {
  const shiki = await started();
  await shiki.loadLanguage(LANGUAGES[language]);
  return shiki.codeToTokens(text, { lang: language, themes: THEMES, defaultColor: false }).tokens;
};

function useTokens(text: string, name?: string) {
  const [found, setFound] = useState<{ text: string; lines: ThemedToken[][] }>();
  useEffect(() => {
    const language = languageOf(name);
    let left = false;
    if (language)
      tokensOf(text, language).then(
        (lines) => !left && setFound({ text, lines }),
        () => {},
      );
    return () => {
      left = true;
    };
  }, [text, name]);
  return found?.text === text ? found.lines : undefined;
}

export function Code({ text, language, label }: { text: string; language?: string; label: string }) {
  const lines = useTokens(text, language);
  return (
    <pre className={classes.code} tabIndex={0} role="group" aria-label={label}>
      <code>
        {lines
          ? lines.map((line, at) => (
              <span key={at}>
                {at > 0 && '\n'}
                {line.map((token, part) => (
                  <span key={part} style={token.htmlStyle as CSSProperties}>
                    {token.content}
                  </span>
                ))}
              </span>
            ))
          : text}
      </code>
    </pre>
  );
}
