<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'PageShield',
		category: 'surface',
		role: 'the clear sheet under an open menu that takes a press meant to close it, so the page never hears that press',
		basis: 'site:<div>',
		states: ['up']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: it is clear and fills the window. */
	/* WHY NOT BITS-UI: the library has no such layer. */
	interface Props {
		up: boolean;
		spare?: HTMLElement | null;
		layer?: 'menu-shield' | 'drawer';
	}

	let { up, spare = null, layer = 'menu-shield' }: Props = $props();

	let held = $state(false);

	const CLICK_LATEST = 500;

	let endGesture: (() => void) | null = null;

	function press(): void {
		endGesture?.();
		held = true;
		let late: ReturnType<typeof setTimeout> | null = null;
		const listening: [string, () => void][] = [];
		const listen = (type: string, handler: () => void) => {
			window.addEventListener(type, handler, true);
			listening.push([type, handler]);
		};
		const done = () => {
			for (const [type, handler] of listening) window.removeEventListener(type, handler, true);
			listening.length = 0;
			if (late) clearTimeout(late);
			late = null;
			endGesture = null;
			setTimeout(() => (held = false), 0);
		};
		const released = () => {
			late = setTimeout(done, CLICK_LATEST);
		};
		listen('pointerup', released);
		listen('pointercancel', done);
		listen('contextmenu', done);
		listen('click', done);
		endGesture = done;
	}

	$effect(() => () => endGesture?.());

	let hole = $state<DOMRect | null>(null);

	$effect(() => {
		if (!(up || held) || !spare) {
			hole = null;
			return;
		}
		const target = spare;
		const measure = () => (hole = target.getBoundingClientRect());
		measure();
		const watch = new ResizeObserver(measure);
		for (let box: Element | null = target; box; box = box.parentElement) watch.observe(box);
		window.addEventListener('resize', measure);
		window.addEventListener('scroll', measure, true);
		return () => {
			watch.disconnect();
			window.removeEventListener('resize', measure);
			window.removeEventListener('scroll', measure, true);
		};
	});

	const clip = $derived.by(() => {
		if (!hole) return undefined;
		const { left: l, top: t, right: r, bottom: b } = hole;
		return (
			`polygon(evenodd, 0 0, 100% 0, 100% 100%, 0 100%, 0 0, ` +
			`${l}px ${t}px, ${r}px ${t}px, ${r}px ${b}px, ${l}px ${b}px, ${l}px ${t}px)`
		);
	});
</script>

{#if up || held}
	<div
		class="page-shield"
		role="presentation"
		aria-hidden="true"
		style:z-index="var(--z-{layer})"
		style:clip-path={clip}
		onpointerdown={press}
		oncontextmenu={(event) => event.preventDefault()}
	></div>
{/if}

<style>
	.page-shield {
		position: fixed;
		inset: 0;
		pointer-events: auto;
		background: transparent;
	}
</style>
