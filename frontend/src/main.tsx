import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ThemeProvider } from 'next-themes';

import App from './App';
import './index.css';
import { Toaster } from '@/components/ui/sonner';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      refetchOnWindowFocus: false,
    },
  },
});

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      {/* 深色模式：class 策略（html.dark），localStorage 键 mirrorx-theme 与旧版兼容，
          未保存时跟随系统 prefers-color-scheme */}
      <ThemeProvider
        attribute="class"
        defaultTheme="system"
        storageKey="mirrorx-theme"
        enableSystem
        disableTransitionOnChange
      >
        <App />
        <Toaster position="top-center" richColors duration={4000} />
      </ThemeProvider>
    </QueryClientProvider>
  </StrictMode>,
);
