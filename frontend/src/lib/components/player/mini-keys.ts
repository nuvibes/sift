import { claim } from '$lib/player/keys';
import { mini } from '$lib/player/mini.svelte';
import { SKIP_SECONDS } from '$lib/player/skip';
import type { Actions, Asked, PlayerAction } from '$lib/shell/shortcuts';
import { muteEcho, playEcho, skipEcho, type Echo } from '$lib/theater/echoes';

interface PanelPlayer {
	togglePlayback(): void;
	isPaused(): boolean;
	toggleSound(): void;
	isMuted(): boolean;
	jumpBy(seconds: number): void;
}

interface PanelKeys {
	isClip(): boolean;
	player(): PanelPlayer | null;
	assetId(): string | null;
	docked(): boolean;
	save(id: string): void;
	expand(fill?: boolean): void;
	echo(what: Echo): void;
	flash(after: 'adjust' | 'change'): void;
}

export function panelKeys(panel: PanelKeys): Actions<PlayerAction> {
	function jumpWith({ key }: Asked, by: number): boolean {
		if (!panel.isClip()) return false;
		if (key !== null) claim(key);
		panel.player()?.jumpBy(by);
		if (key !== null) panel.echo(skipEcho(by));
		panel.flash('adjust');
		return true;
	}

	return {
		'player.back': (asked) => jumpWith(asked, -SKIP_SECONDS),
		'player.forward': (asked) => jumpWith(asked, SKIP_SECONDS),
		'player.playPause': ({ key }) => {
			if (!panel.isClip()) return false;
			const on = key?.target as HTMLElement | null;
			if (on?.tagName === 'BUTTON' || on?.tagName === 'A') return false;
			if (key !== null) claim(key);
			const player = panel.player();
			player?.togglePlayback();
			if (key !== null && player) panel.echo(playEcho(player.isPaused()));
			panel.flash('change');
			return true;
		},
		'player.save': ({ key }) => {
			const id = panel.assetId();
			if (id === null) return false;
			if (key !== null) claim(key);
			panel.save(id);
			return true;
		},
		'player.corner': ({ key }) => {
			if (key !== null) claim(key);
			if (mini.bar && !panel.docked()) mini.toPanel();
			else panel.expand();
			return true;
		},
		'player.mute': ({ key }) => {
			const player = panel.player();
			if (!panel.isClip() || !player) return false;
			if (key !== null) claim(key);
			if (!key?.repeat) player.toggleSound();
			if (key !== null && !key.repeat) panel.echo(muteEcho(player.isMuted()));
			panel.flash('adjust');
			return true;
		},
		'player.audioOnly': ({ key }) => {
			if (!panel.isClip()) return false;
			if (key !== null) claim(key);
			if (!mini.bar && !panel.docked()) mini.toBar();
			else if (panel.docked()) panel.expand();
			else mini.toPanel();
			panel.flash('change');
			return true;
		},
		'player.fill': ({ key }) => {
			if (!panel.isClip()) return false;
			if (key !== null) claim(key);
			panel.expand(true);
			return true;
		}
	};
}
