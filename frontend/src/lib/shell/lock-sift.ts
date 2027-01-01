import { goto } from '$app/navigation';
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { mini } from '$lib/player/mini.svelte';
import { session } from '$lib/shell/session.svelte';
import { vault } from '$lib/shell/vault.svelte';

export async function lockSift(): Promise<void> {
	let outcome = 'signed_out';
	try {
		outcome = (await api.post<components['schemas']['LockResponse']>('/auth/lock')).outcome;
	} catch {
		try {
			await api.post('/auth/logout');
		} catch {}
		outcome = 'signed_out';
	}
	mini.close();
	if (outcome === 'locked') {
		vault.sessionLocked();
		await session.load();
		await goto('/locked', { replace: true });
		return;
	}
	session.forget();
	await goto('/login', { replace: true });
}
