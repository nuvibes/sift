import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type Repair = components['schemas']['RepairView'];

export const IDLE: Repair = { state: 'idle', step: null, seconds_left: null };

export async function repairState(): Promise<Repair> {
	try {
		return await api.get<Repair>('/library/repair');
	} catch {
		return IDLE;
	}
}

export async function askRepair(): Promise<Repair> {
	return api.post<Repair>('/library/repair');
}
