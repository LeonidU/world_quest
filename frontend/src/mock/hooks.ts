import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as stub from "./api";
import type { Campaign, SettingsInput, WorldDraft } from "./types";

const keys = {
  worlds: ["worlds"] as const,
  world: (id: string) => ["worlds", id] as const,
  campaign: (id: string) => ["campaign", id] as const,
  settings: ["settings"] as const,
};

export const useWorlds = () => useQuery({ queryKey: keys.worlds, queryFn: stub.listWorlds });

export const useWorld = (id: string) =>
  useQuery({ queryKey: keys.world(id), queryFn: () => stub.getWorld(id), retry: false });

export function useCreateWorld() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (draft: WorldDraft) => stub.createWorld(draft),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.worlds }),
  });
}

export function useDeleteWorld() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => stub.deleteWorld(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.worlds }),
  });
}

export const useCampaign = (worldId: string) =>
  useQuery({ queryKey: keys.campaign(worldId), queryFn: () => stub.getCampaign(worldId), retry: false });

function useCampaignMutation<A>(worldId: string, fn: (arg: A) => Promise<Campaign>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (campaign) => qc.setQueryData(keys.campaign(worldId), campaign),
  });
}

export function useSendTurn(worldId: string) {
  return useCampaignMutation(worldId, async (action: string) => (await stub.sendTurn(worldId, action)).campaign);
}

export function useRegenerate(worldId: string) {
  return useCampaignMutation(worldId, async () => (await stub.regenerate(worldId)).campaign);
}

export function useRestart(worldId: string) {
  return useCampaignMutation(worldId, () => stub.restartCampaign(worldId));
}

export function useSetCompanion(worldId: string) {
  return useCampaignMutation(worldId, ({ id, join }: { id: string; join: boolean }) =>
    stub.setCompanion(worldId, id, join),
  );
}

export const useGenerateCharacter = () => useMutation({ mutationFn: stub.generateCharacter });

export const useSettings = () => useQuery({ queryKey: keys.settings, queryFn: stub.getSettings });

export function useSaveSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: SettingsInput) => stub.saveSettings(input),
    onSuccess: (settings) => qc.setQueryData(keys.settings, settings),
  });
}
