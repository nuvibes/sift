<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'TargetEdge',
		category: 'primitive',
		role: 'the dashed accent edge walking round whatever is about to be acted on: a drop target, an aimed or hovered Theater cell',
		basis: 'own',
		states: ['moving', 'still', 'wash']
	} satisfies DesignEntry;

	/* One listener for every edge on the page: a hidden tab draws nothing, so nothing walks. */
	let tabHidden = $state(false);
	let listening = false;

	function listen(): void {
		if (listening || typeof document === 'undefined') return;
		listening = true;
		const read = () => (tabHidden = document.visibilityState === 'hidden');
		read();
		document.addEventListener('visibilitychange', read);
	}
</script>

<script lang="ts">
	/*
	 * WHY NOT BITS-UI: bits-ui has no such primitive; this is a drawn line with no behaviour. Four
	 * dashed gradients rather than a dashed border, because a border's dashes cannot move: each
	 * gradient's position walks one dash along, on the edge's own layer (`will-change`), so the
	 * picture under it is never painted again; it stands still under reduced motion and in a
	 * hidden tab.
	 */
	import { motion } from '$lib/shell/motion.svelte';

	type Radius = 'none' | 'sm' | 'md' | 'lg' | 'xl' | 'tile' | 'stage';

	interface Props {
		/** The accent tint under the line, for a target that is lit as well as edged. */
		wash?: boolean;
		/** The corner of the thing it edges, so the line follows it. */
		radius?: Radius;
		/** The stacking layer over the thing's own content. */
		layer?: number;
	}

	let { wash = false, radius = 'none', layer }: Props = $props();

	listen();
	const moving = $derived(!tabHidden && !motion.reduced);
</script>

<span
	class="target-edge r-{radius}"
	class:wash
	class:moving
	style:z-index={layer}
	aria-hidden="true"
	data-target-edge
>
</span>

<style>
	/* Takes no pointer: it marks a target and must never become one. */
	.target-edge {
		position: absolute;
		inset: 0;
		border-radius: var(--edge-radius);
		pointer-events: none;
		--edge-radius: 0;
	}

	.r-sm {
		--edge-radius: var(--radius-sm);
	}

	.r-md {
		--edge-radius: var(--radius-md);
	}

	.r-lg {
		--edge-radius: var(--radius-lg);
	}

	.r-xl {
		--edge-radius: var(--radius-xl);
	}

	.r-tile {
		--edge-radius: var(--tile-radius);
	}

	.r-stage {
		--edge-radius: var(--stage-radius, 0);
	}

	.wash {
		background-color: var(--sift-accent-wash);
	}

	/* Top and bottom run across, the sides run down; one dash and its gap are `--march-dash`. */
	.target-edge {
		background-image:
			linear-gradient(90deg, var(--sift-accent) 60%, transparent 0),
			linear-gradient(90deg, var(--sift-accent) 60%, transparent 0),
			linear-gradient(0deg, var(--sift-accent) 60%, transparent 0),
			linear-gradient(0deg, var(--sift-accent) 60%, transparent 0);
		background-repeat: repeat-x, repeat-x, repeat-y, repeat-y;
		background-size:
			var(--march-dash) var(--focus-width),
			var(--march-dash) var(--focus-width),
			var(--focus-width) var(--march-dash),
			var(--focus-width) var(--march-dash);
		background-position:
			0 0,
			0 100%,
			0 0,
			100% 0;
		will-change: transform;
	}

	.moving {
		animation: march var(--dur-march) linear infinite;
	}
</style>
