import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { useCurrentUser } from "./useAuth";

export function RequireAuth({ children }: { children: ReactNode }) {
  const { data: user, isPending, isError } = useCurrentUser();
  const location = useLocation();

  if (isPending) return <p className="muted center">Загрузка…</p>;
  if (isError) return <p className="error center">Сервер недоступен, попробуй обновить страницу</p>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return children;
}

/** For login/register: logged-in users go straight to the app. */
export function GuestOnly({ children }: { children: ReactNode }) {
  const { data: user, isPending } = useCurrentUser();
  if (isPending) return <p className="muted center">Загрузка…</p>;
  if (user) return <Navigate to="/" replace />;
  return children;
}
