import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AxiosError } from "axios";
import App from "./App";
import { AuthProvider } from "./auth/AuthContext";
import { DemoProvider } from "./components/forms";
import { ToastProvider } from "./components/toast";
import { PageMetaProvider } from "./components/pageMeta";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "@fontsource/inter/700.css";
import "./styles/index.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      // never retry 4xx (403/404 are answers, not glitches)
      retry: (count, err) => !(err instanceof AxiosError && (err.response?.status ?? 500) < 500) && count < 2,
    },
  },
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthProvider>
          <DemoProvider>
            <ToastProvider>
              <PageMetaProvider>
                <App />
              </PageMetaProvider>
            </ToastProvider>
          </DemoProvider>
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>,
);
