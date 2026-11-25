import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

/** Pages publish their title + breadcrumbs; the top bar and <title> render them. */
export interface Crumb { label: string; to?: string }
interface Meta { title: string; crumbs: Crumb[] }

const Ctx = createContext<{ meta: Meta; set: (m: Meta) => void }>({ meta: { title: "", crumbs: [] }, set: () => {} });
const PRODUCT = "Legal Case Management System";

export function PageMetaProvider({ children }: { children: ReactNode }) {
  const [meta, set] = useState<Meta>({ title: "", crumbs: [] });
  return <Ctx.Provider value={{ meta, set }}>{children}</Ctx.Provider>;
}

export function usePageMeta() {
  return useContext(Ctx).meta;
}

export function usePage(title: string, crumbs: Crumb[] = []) {
  const { set } = useContext(Ctx);
  const key = JSON.stringify(crumbs);
  useEffect(() => {
    set({ title, crumbs });
    document.title = title ? `${title} · ${PRODUCT}` : PRODUCT;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [title, key, set]);
}
