import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { PIN_DIGITS } from '$lib/components/common/PinBox.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';

export type VaultState = components['schemas']['VaultState'];

const SHUT = 'shut';
const tabs = typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel('sift.vault');

export type UnlockFailure = 'wrong-pin' | 'too-many-attempts';

type SetPinFailure = 'wrong-password' | 'not-a-pin';

export class Vault {
	unlocked = $state(false);
	pinSet = $state(false);
	loaded = $state(false);

	generation = $state(0);

	async load(): Promise<void> {
		const state = await api.get<VaultState>('/vault');
		this.#sessionLocked = false;
		this.#adopt(state);
		this.loaded = true;
	}

	async unlock(pin: string): Promise<UnlockFailure | null> {
		try {
			this.#adopt(await api.post<VaultState>('/vault/unlock', { body: { pin } }));
			if (pin.length < PIN_DIGITS) vaultPrompt.creating = 'longer';
			return null;
		} catch (error) {
			if (error instanceof ApiError && error.status === 401) return 'wrong-pin';
			if (error instanceof ApiError && error.status === 429) return 'too-many-attempts';
			throw error;
		}
	}

	async setPin(pin: string, password: string): Promise<SetPinFailure | null> {
		try {
			await api.put<void>('/auth/pin', { body: { pin, current_password: password } });
		} catch (error) {
			if (error instanceof ApiError && error.status === 401) return 'wrong-password';
			if (error instanceof ApiError && error.status === 422) return 'not-a-pin';
			throw error;
		}
		await this.load();
		return null;
	}

	async lock(options: { keepalive?: boolean } = {}): Promise<boolean> {
		if (this.#sessionLocked) return true;
		let reached = true;
		try {
			await api.post<void>('/vault/lock', { keepalive: options.keepalive });
		} catch {
			reached = false;
		}
		this.#adopt({ unlocked: false, pin_set: this.pinSet });
		tabs?.postMessage(SHUT);
		return reached;
	}

	async loadAgain(): Promise<void> {
		try {
			await this.load();
		} catch {
			this.shutElsewhere();
		}
	}

	shutElsewhere(): void {
		this.#adopt({ unlocked: false, pin_set: this.pinSet });
	}

	#sessionLocked = false;

	sessionLocked(): void {
		this.#sessionLocked = true;
	}

	#adopt(state: VaultState): void {
		const changed = state.unlocked !== this.unlocked;
		this.unlocked = state.unlocked;
		this.pinSet = state.pin_set;
		if (!changed) return;
		this.generation += 1;
		libraryChanges.changed();
	}
}

export const vault = new Vault();

tabs?.addEventListener('message', (event) => {
	if (event.data === SHUT) vault.shutElsewhere();
});

class VaultPrompt {
	#asking = $state(false);

	#waiting: ((opened: boolean) => void)[] = [];

	get asking(): boolean {
		return this.#asking;
	}

	set asking(next: boolean) {
		this.#asking = next;
		if (next) return;
		this.reason = null;
		const waiting = this.#waiting.splice(0);
		for (const resolve of waiting) resolve(vault.unlocked);
	}

	creating = $state<'first' | 'longer' | null>(null);

	reason = $state<string | null>(null);

	ask(): void {
		if (vault.loaded && !vault.pinSet) {
			this.creating = 'first';
			return;
		}
		this.asking = true;
	}

	opened(reason?: string): Promise<boolean> {
		this.reason = reason ?? null;
		this.ask();
		if (!this.#asking) this.reason = null;
		if (!this.#asking) return Promise.resolve(false);
		return new Promise((resolve) => this.#waiting.push(resolve));
	}
}

export const vaultPrompt = new VaultPrompt();

export const hiddenPress = {
	get icon(): 'visibility' | 'visibility_off' {
		return vault.unlocked ? 'visibility' : 'visibility_off';
	},
	get name(): string {
		return vault.unlocked ? 'Lock Hidden' : 'Unlock Hidden';
	},
	get label(): string {
		if (vault.unlocked || !vault.loaded) return hiddenPress.name;
		return vault.pinSet ? 'Unlock Hidden with your PIN' : 'Create a PIN to use Hidden';
	},
	press(): void {
		if (vault.unlocked) void vault.lock();
		else vaultPrompt.ask();
	}
};
