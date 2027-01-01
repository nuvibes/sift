import { goto } from '$app/navigation';
import { stopAccountScopedReaders } from '$lib/shell/account-scoped';
import { api, ApiError, requestsInFlight } from '$lib/api/client';
import { faultIn } from '$lib/api/fault';
import { mini } from '$lib/player/mini.svelte';
import { session } from '$lib/shell/session.svelte';
import { theme } from '$lib/theme/theme.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

export const LANDING_WAIT_MS = 2000;
const LANDING_STEP_MS = 50;

// quirk: A browser writes every refused request into its console as an error
async function letRequestsLand(): Promise<void> {
	for (let waited = 0; requestsInFlight() && waited < LANDING_WAIT_MS; waited += LANDING_STEP_MS) {
		await new Promise((done) => setTimeout(done, LANDING_STEP_MS));
	}
}

export async function signOut(): Promise<void> {
	stopAccountScopedReaders();
	await letRequestsLand();
	try {
		await api.post('/auth/logout');
	} catch (error) {
		if (!(error instanceof ApiError) || faultIn(error)) {
			toasts.show("You're signed out on this device, but Sift couldn't confirm it", {
				tone: 'error',
				partFailure: error
			});
		}
	}
	session.forget();
	mini.close();
	theme.forget();
	sessionStorage.clear();
	await goto('/');
}
