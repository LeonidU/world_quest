import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import * as server from "./api";
import type { Campaign, Character, FactBook, FactInput, SettingsInput, WorldDraft } from "./types";

const keys = {
  worlds: ["worlds"] as const,
  world: (id: string) => ["worlds", id] as const,
  campaign: (id: string) => ["campaign", id] as const,
  facts: (id: string) => ["facts", id] as const,
  settings: ["settings"] as const,
};

export const useWorlds = () => useQuery({ queryKey: keys.worlds, queryFn: server.listWorlds });

export const useWorld = (id: string) =>
  useQuery({ queryKey: keys.world(id), queryFn: () => server.getWorld(id), retry: false });

export function useCreateWorld() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (draft: WorldDraft) => server.createWorld(draft),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.worlds }),
  });
}

/** Saves an edited world. The running game picks the changes up from the next turn. */
export function useUpdateWorld(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (draft: WorldDraft) => server.updateWorld(id, draft),
    onSuccess: (world) => {
      qc.setQueryData(keys.world(id), world);
      void qc.invalidateQueries({ queryKey: keys.worlds, exact: true });
      // Companions may have joined or left the party.
      void qc.invalidateQueries({ queryKey: keys.campaign(id) });
    },
  });
}

export function useDeleteWorld() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => server.deleteWorld(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.worlds }),
  });
}

export const useCampaign = (worldId: string) =>
  useQuery({ queryKey: keys.campaign(worldId), queryFn: () => server.getCampaign(worldId), retry: false });

function useCampaignMutation<A>(worldId: string, fn: (arg: A) => Promise<Campaign>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (campaign) => qc.setQueryData(keys.campaign(worldId), campaign),
  });
}

export function useRestart(worldId: string) {
  return useCampaignMutation(worldId, () => server.restartCampaign(worldId));
}

export function useSetCompanion(worldId: string) {
  return useCampaignMutation(worldId, ({ id, join }: { id: string; join: boolean }) =>
    server.setCompanion(worldId, id, join),
  );
}

export function useUpdateCharacter(worldId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (card: Character) => server.updateCharacter(worldId, card),
    onSuccess: (campaign) => {
      qc.setQueryData(keys.campaign(worldId), campaign);
      // An initial companion's card lives in the world too.
      void qc.invalidateQueries({ queryKey: keys.world(worldId) });
    },
  });
}

export function useEditMessage(worldId: string) {
  return useCampaignMutation(worldId, ({ id, text }: { id: string; text: string }) =>
    server.editMessage(worldId, id, text),
  );
}

export function useDeleteMessage(worldId: string) {
  return useCampaignMutation(worldId, (id: string) => server.deleteMessage(worldId, id));
}

export function useDeleteCharacter(worldId: string) {
  return useCampaignMutation(worldId, (id: string) => server.deleteCharacter(worldId, id));
}

/** The book of facts; the game changes it, so it is asked for anew every time it is opened. */
export const useFacts = (worldId: string) =>
  useQuery({
    queryKey: keys.facts(worldId),
    queryFn: () => server.getFacts(worldId),
    retry: false,
    staleTime: 0,
    refetchOnMount: "always",
  });

function useFactMutation<A>(worldId: string, fn: (arg: A) => Promise<FactBook>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (book) => qc.setQueryData(keys.facts(worldId), book),
  });
}

export const useSaveFact = (worldId: string) =>
  useFactMutation(worldId, ({ id, fact }: { id: string | null; fact: FactInput }) =>
    server.saveFact(worldId, id, fact),
  );

export const useDeleteFact = (worldId: string) =>
  useFactMutation(worldId, (id: string) => server.deleteFact(worldId, id));

/** Catches up on lines not read yet, batch by batch, until none are left or `stop` is called. */
export function useReadChronicle(worldId: string) {
  const qc = useQueryClient();
  const stopped = useRef(false);
  const m = useMutation({
    mutationFn: async () => {
      stopped.current = false;
      let left = Infinity;
      while (!stopped.current) {
        const book = await server.readChronicle(worldId);
        qc.setQueryData(keys.facts(worldId), book);
        // No progress means the chronicle is being changed elsewhere: do not spin.
        if (book.pending === 0 || book.pending >= left) break;
        left = book.pending;
      }
    },
    onSettled: () => void qc.invalidateQueries({ queryKey: keys.campaign(worldId) }),
  });
  const stop = useCallback(() => {
    stopped.current = true;
  }, []);
  // Leaving the page ends the reading after the current batch.
  useEffect(() => stop, [stop]);
  return { start: () => m.mutate(), stop, busy: m.isPending, error: m.error?.message ?? null };
}

/** Live state of a turn while the server streams it. */
export type TurnProgress = {
  /** The player's action, or null when the last answer is being rewritten. */
  action: string | null;
  status: string;
  /** Lines of the answer already written (saved together once the answer is complete). */
  lines: server.LiveLine[];
  /** The line being written right now. */
  current: server.LiveLine | null;
  newcomers: Character[];
};

/** Plays a turn over SSE, exposing the narration as it arrives. */
export function useTurn(worldId: string) {
  const qc = useQueryClient();
  const [progress, setProgress] = useState<TurnProgress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);

  const run = useCallback(
    async (action: string | null): Promise<Campaign | null> => {
      abort.current?.abort();
      const ctrl = new AbortController();
      abort.current = ctrl;
      setError(null);
      setProgress({ action, status: "Отправляем…", lines: [], current: null, newcomers: [] });
      try {
        const campaign = await server.streamTurn(
          worldId,
          action,
          (e) =>
            setProgress((p) => {
              if (!p) return p;
              switch (e.kind) {
                case "status":
                  return { ...p, status: e.text };
                case "npc":
                  return { ...p, newcomers: [...p.newcomers, e.character] };
                case "lineStart":
                  return { ...p, status: "", current: { role: e.role, name: e.name, text: "" } };
                case "delta":
                  return p.current ? { ...p, current: { ...p.current, text: p.current.text + e.text } } : p;
                case "line":
                  return { ...p, current: null, lines: [...p.lines, e.line] };
                case "lineSkip":
                  return { ...p, current: null };
              }
            }),
          ctrl.signal,
        );
        qc.setQueryData(keys.campaign(worldId), campaign);
        return campaign;
      } catch (e) {
        if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : String(e));
        return null;
      } finally {
        if (abort.current === ctrl) {
          abort.current = null;
          setProgress(null);
        }
      }
    },
    [qc, worldId],
  );

  return { run, progress, error, busy: progress !== null };
}

/** Live state of a god-mode scene while the server streams it. */
export type AutoProgress = {
  status: string;
  /** The line being written right now. */
  current: { role: "npc" | "narrator"; name: string; text: string } | null;
  /** Lines written (and saved) in this run, and how many were asked for. */
  written: number;
  limit: number;
  newcomers: Character[];
};

/**
 * God mode: runs a scene over SSE. Finished lines go straight into the campaign cache,
 * so stopping keeps them on screen; the line being written is dropped.
 */
export function useAutoScene(worldId: string) {
  const qc = useQueryClient();
  const [progress, setProgress] = useState<AutoProgress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);

  const run = useCallback(
    async (limit: number, direction: string): Promise<boolean> => {
      abort.current?.abort();
      const ctrl = new AbortController();
      abort.current = ctrl;
      setError(null);
      setProgress({ status: "Боги смотрят вниз…", current: null, written: 0, limit, newcomers: [] });
      try {
        const campaign = await server.streamAuto(
          worldId,
          { limit, direction },
          (e) => {
            if (e.kind === "line") {
              qc.setQueryData<Campaign>(keys.campaign(worldId), (c) =>
                c ? { ...c, messages: [...c.messages, e.message] } : c,
              );
            } else if (e.kind === "npc") {
              qc.setQueryData<Campaign>(keys.campaign(worldId), (c) =>
                c ? { ...c, encountered: [...c.encountered, e.character] } : c,
              );
            }
            setProgress((p) => {
              if (!p) return p;
              switch (e.kind) {
                case "status":
                  return { ...p, status: e.text };
                case "lineStart":
                  return { ...p, status: "", current: { role: e.role, name: e.name, text: "" } };
                case "delta":
                  return p.current ? { ...p, current: { ...p.current, text: p.current.text + e.text } } : p;
                case "line":
                  // The will of the gods comes back as a saved line too, but is not one of the lines.
                  return e.message.role === "system" ? p : { ...p, current: null, written: p.written + 1 };
                default:
                  return p;
              }
            });
          },
          ctrl.signal,
        );
        qc.setQueryData(keys.campaign(worldId), campaign);
        return true;
      } catch (e) {
        if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : String(e));
        // A "will of the gods" note may have been saved before the failure or the stop.
        void qc.invalidateQueries({ queryKey: keys.campaign(worldId) });
        return false;
      } finally {
        if (abort.current === ctrl) {
          abort.current = null;
          setProgress(null);
        }
      }
    },
    [qc, worldId],
  );

  const stop = useCallback(() => abort.current?.abort(), []);

  return { run, stop, progress, error, busy: progress !== null };
}

export const useGenerateCharacter = () => useMutation({ mutationFn: server.generateCharacter });

export const useSettings = () => useQuery({ queryKey: keys.settings, queryFn: server.getSettings });

export function useSaveSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: SettingsInput) => server.saveSettings(input),
    onSuccess: (settings) => qc.setQueryData(keys.settings, settings),
  });
}
