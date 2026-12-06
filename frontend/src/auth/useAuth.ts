import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, type User } from "../api/client";

const ME_KEY = ["auth", "me"] as const;

/** Current user, or null when not logged in. */
export function useCurrentUser() {
  return useQuery({
    queryKey: ME_KEY,
    queryFn: async (): Promise<User | null> => {
      const { data, response } = await api.GET("/api/auth/me");
      if (response.status === 401) return null;
      if (!data) throw new Error("Не удалось проверить сессию");
      return data;
    },
    staleTime: 5 * 60 * 1000,
    retry: false,
  });
}

export function useLogin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { login: string; password: string }) => {
      const { data, error } = await api.POST("/api/auth/login", { body });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    onSuccess: (user) => qc.setQueryData(ME_KEY, user),
  });
}

export function useRegister() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { username: string; email: string; password: string }) => {
      const { data, error } = await api.POST("/api/auth/register", { body });
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
    onSuccess: (user) => qc.setQueryData(ME_KEY, user),
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      await api.POST("/api/auth/logout");
    },
    onSettled: () => {
      qc.setQueryData(ME_KEY, null);
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
    },
  });
}
