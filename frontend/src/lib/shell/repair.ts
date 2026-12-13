/* A repair of the damaged library: how it stands, asked of anyone, and the admin's press. */
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type Repair = components['schemas']['RepairView'];

/** No repair running, nothing left to say about one. */
export const IDLE: Repair = { state: 'idle', step: null, seconds_left: null };

/** How a repair stands; idle when the server cannot be asked (it may be starting again). */
export async function repairState(): Promise<Repair> {
	try {
		return await api.get<Repair>('/library/repair');
	} catch {
		return IDLE;
	}
}

/** Ask the server to repair the library. A refusal throws with the server's sentence. */
export async function askRepair(): Promise<Repair> {
	return api.post<Repair>('/library/repair');
}
