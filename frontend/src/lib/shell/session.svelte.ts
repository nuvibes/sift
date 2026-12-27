import { api, setCsrfToken, ApiError, Unreachable } from '$lib/api/client';
import { DRAW_WAIT_MS } from '$lib/shell/unreachable';
import type { components } from '$lib/api/schema';

/* LIVE: followed by routes/+layout.svelte (whether the saved keys are locked, read again when the live connection comes up and on the jobs bell while they are; who is signed in moves nothing here: the live connection is keyed on it, and a session ended elsewhere closes the connection) */

/* Who is signed in. Nothing here is a permission: every endpoint checks for itself. */

export type Viewer = components['schemas']['ViewerResponse'];

/** The waits before a page's first question is asked again: a dropped connection is back at once,
 * and the last is the live connection's wait before it dials back in. */
const ASK_AGAIN_MS = [500, 2000] as const;

/** Whether the server never answered, or answered that it is not well: neither is about who asked. */
function mayPass(error: unknown): boolean {
	return error instanceof Unreachable || (error instanceof ApiError && error.status >= 500);
}

class Session {
	/** null means nobody is signed in; undefined means not asked yet. */
	viewer = $state<Viewer | null | undefined>(undefined);

	readonly isAdmin = $derived(this.viewer?.role === 'admin');
	readonly isSignedIn = $derived(this.viewer != null);
	readonly adminUnlocked = $derived(this.isAdmin && this.viewer?.locked !== true);
	/** A courtesy; the save endpoint is the control. */
	readonly canSave = $derived(this.viewer?.can_save_to_device ?? false);
	readonly secretsLocked = $derived(this.viewer?.secrets_locked === true);

	/** The answer also carries the CSRF token. */
	async load(): Promise<void> {
		try {
			const viewer = await api.get<Viewer>('/auth/me');
			this.#take(viewer);
			setCsrfToken(viewer.csrf_token, viewer);
		} catch (error) {
			// A 401 is the ordinary answer before signing in.
			if (error instanceof ApiError && error.status === 401) {
				this.viewer = null;
				setCsrfToken(null);
				return;
			}
			throw error;
		}
	}

	/** The first ask of a page, which draws nothing until it is answered: asked again by itself. */
	async begin(): Promise<void> {
		for (const wait of ASK_AGAIN_MS) {
			try {
				return await this.load();
			} catch (error) {
				if (!mayPass(error)) throw error;
			}
			await new Promise((done) => setTimeout(done, wait));
			// Answered meanwhile: the window coming to the front asks too.
			if (this.viewer !== undefined) return;
		}
		await this.load();
	}

	/** Only the locked flag and `boot` are taken, so nothing keyed on who is signed in restarts. */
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
		} catch {
			// The next ask says.
		}
	}

	adopt(viewer: Viewer): void {
		this.#take(viewer);
		setCsrfToken(viewer.csrf_token, viewer);
	}

	/**
	 * The same person answering again moves only the fields that changed: the connection, the
	 * queue and the rail are keyed on who is signed in, and a new object would start each over.
	 */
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

/**
 * Public: there is nobody signed in to ask on behalf of. Never answered counts as not reached: the
 * screens that ask draw nothing until this settles, and draw their form when it fails.
 */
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

/* The answer asked ahead, taken by the next `needsSetup` and never by a later one. */
let early: Promise<boolean> | null = null;

/**
 * Asked beside `/auth/me` by a page landing on the sign-in or setup screen, which asks the same
 * the moment it is drawn: the two go out together rather than one after the other.
 */
export function askSetupAhead(): void {
	if (early !== null) return;
	const asking = askSetup();
	// The screen that takes it hears any failure; one never taken must not go unhandled.
	asking.catch(() => undefined);
	early = asking;
}

export const session = new Session();
