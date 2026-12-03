// Series pinned to Home. The list lives on the server (meta), so the Mac and
// the iPad agree; toggling is optimistic.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { getPins, putPins } from './api';
import { qk } from './queryKeys';
import { showToast } from './toast';
import type { PinsResponse } from './types';

export const MAX_PINS = 12;

export function usePins() {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: qk.pins,
    queryFn: () => getPins().then((r) => r.data),
    staleTime: 5 * 60_000,
  });
  const ids = query.data?.series_ids ?? [];

  const save = useMutation({
    mutationFn: (next: string[]) => putPins(next).then((r) => r.data),
    onMutate: (next) => {
      const prev = queryClient.getQueryData<PinsResponse>(qk.pins);
      if (prev) {
        queryClient.setQueryData<PinsResponse>(qk.pins, {
          series_ids: next,
          series: prev.series.filter((s) => next.includes(s.series_id)),
        });
      }
      return { prev };
    },
    onSuccess: (data) => queryClient.setQueryData(qk.pins, data),
    onError: (_e, _next, ctx) => {
      if (ctx?.prev) queryClient.setQueryData(qk.pins, ctx.prev);
      showToast('COULD NOT UPDATE PINS', 'error');
    },
  });

  const toggle = (seriesId: string) => {
    if (ids.includes(seriesId)) {
      save.mutate(ids.filter((i) => i !== seriesId));
    } else if (ids.length >= MAX_PINS) {
      showToast(`PIN LIMIT IS ${MAX_PINS} — UNPIN ONE FIRST`, 'error');
    } else {
      save.mutate([...ids, seriesId]);
    }
  };

  return { ids, series: query.data?.series ?? [], isPinned: (id: string) => ids.includes(id), toggle };
}
