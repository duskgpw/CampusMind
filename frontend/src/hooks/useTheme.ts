import { useCallback, useEffect, useState } from 'react';

export type Theme = 'light' | 'dark' | 'system';

// 与 index.html 防闪烁脚本约定同名键：解析前先按该键同步主题，避免刷新白屏闪烁
export const THEME_KEY = 'cm_theme';

const prefersDark = window.matchMedia('(prefers-color-scheme: dark)');

function applyTheme(theme: Theme): void {
  const dark = theme === 'dark' || (theme === 'system' && prefersDark.matches);
  document.documentElement.classList.toggle('dark', dark);
  document.documentElement.style.colorScheme = dark ? 'dark' : 'light';
}

function readStoredTheme(): Theme {
  try {
    const stored = localStorage.getItem(THEME_KEY);
    return stored === 'light' || stored === 'dark' ? stored : 'system';
  } catch {
    return 'system';
  }
}

export function useTheme(): { theme: Theme; setTheme: (t: Theme) => void } {
  const [theme, setThemeState] = useState<Theme>(readStoredTheme);

  const setTheme = useCallback((t: Theme) => {
    try {
      localStorage.setItem(THEME_KEY, t);
    } catch {
      /* ignore */
    }
    applyTheme(t);
    setThemeState(t);
  }, []);

  useEffect(() => {
    applyTheme(theme);
    // system 态跟随操作系统亮暗切换
    const onChange = () => {
      if (theme === 'system') applyTheme('system');
    };
    prefersDark.addEventListener('change', onChange);
    return () => prefersDark.removeEventListener('change', onChange);
  }, [theme]);

  return { theme, setTheme };
}