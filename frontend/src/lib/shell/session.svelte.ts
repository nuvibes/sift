import { api, setCsrfToken, ApiError, Unreachable } from '$lib/api/client';
import { DRAW_WAIT_MS } from '$lib/shell/unreachable';
import type { components } from '$lib/api/schema';

/* LIVE: followed by routes/+layout.svelte (whether the saved keys are locked, read again when the live connection comes up and on the jobs bell while they are; who is signed in moves nothing here: the live connection is keyed on it, and a session ended elsewhere closes the connection) */

export type Viewer = components['schemas']['ViewerResponse'];

const ASK_AGAIN_MS = [500, 2000] as const;

function mayPass(error: unknown): boolean {
	return error instanceof Unreachable || (error instanceof ApiError && error.status >= 500);
}

class Session {
	viewer = $state<Viewer | null | undefined>(undefined);

	readonly isAdmin = $derived(this.viewer?.role === 'admin');
	readonly isSignedIn = $derived(this.viewer != null);
	readonly adminUnlocked = $derived(this.isAdmin && this.viewer?.locked !== true);
	readonly canSave = $derived(this.viewer?.can_save_to_device ?? false);
	readonly secretsLocked = $derived(this.viewer?.secrets_locked === true);

	async load(): Promise<void> {
		try {
			const viewer = await api.get<Viewer>('/auth/me');
			this.#take(viewer);
			setCsrfToken(viewer.csrf_token, viewer);
		} catch (error) {
			if (error instanceof ApiError && error.status === 401) {
				this.viewer = null;
				setCsrfToken(null);
				return;
			}
			throw error;
		}
	}

	async begin(): Promise<void> {
		for (const wait of ASK_AGAIN_MS) {
			try {
				return await this.load();
			} catch (error) {
				if (!mayPass(error)) throw error;
			}
			await new Promise((done) => setTimeout(done, wait));
			if (this.viewer !== undefined) return;
		}
		await this.load();
	}

	async recheck(): Promise<void> {
		const before = this.viewer;
		if (!before) return;
		try {
			const viewer = await api.get<Viewer>('/auth/me');
			if (this.viewer?.id !== viewer.id) return;
			if (this.viewer.secrets_locked !== viewer.secrets_locked) {
				this.viewer.secrets_locked = viewer.secrets_locked;
			}
			if (this.viewer.boot !== viewer.boot) this.viewer.boot = viewer.boot;
		} catch {}
	}

	adopt(viewer: Viewer): void {
		this.#take(viewer);
		setCsrfToken(viewer.csrf_token, viewer);
	}

	#take(viewer: Viewer): void {
		const held = this.viewer;
		if (!held || held.id !== viewer.id) {
			this.viewer = viewer;
			return;
		}
		const fields = held as Record<string, unknown>;
		for (const key of new Set([...Object.keys(held), ...Object.keys(viewer)])) {
			const next = (viewer as Record<string, unknown>)[key];
			if (fields[key] !== next) fields[key] = next;
		}
	}

	forget(): void {
		this.viewer = null;
		setCsrfToken(null);
	}
}

export async function needsSetup(): Promise<boolean> {
	const asked = early ?? askSetup();
	early = null;
	let waited: ReturnType<typeof setTimeout> | undefined;
	const tooLong = new Promise<never>((_, fail) => {
		waited = setTimeout(() => fail(new Unreachable()), DRAW_WAIT_MS);
	});
	return Promise.race([asked, tooLong]).finally(() => clearTimeout(waited));
}

async function askSetup(): Promise<boolean> {
	const status = await api.get<components['schemas']['SetupStatusResponse']>('/auth/status');
	return status.needs_setup;
}

let early: Promise<boolean> | null = null;

export function askSetupAhead(): void {
	if (early !== null) return;
	const asking = askSetup();
	asking.catch(() => undefined);
	early = asking;
}

export const session = new Session();
