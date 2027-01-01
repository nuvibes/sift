<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'TargetEdge',
		category: 'primitive',
		role: 'the dashed accent edge walking round whatever is about to be acted on: a drop target, an aimed or hovered Theater cell',
		basis: 'own',
		states: ['moving', 'still', 'wash']
	} satisfies DesignEntry;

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
	/* WHY NOT BITS-UI: bits-ui has no such primitive; this is a drawn line with no behaviour. */
	import { motion } from '$lib/shell/motion.svelte';

	type Radius = 'none' | 'sm' | 'md' | 'lg' | 'xl' | 'tile' | 'stage';

	interface Props {
		wash?: boolean;
		radius?: Radius;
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
	<svg class="line" focusable="false"><rect class="dashes" width="100%" height="100%" /></svg>
</span>

<style>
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

	.target-edge {
		will-change: transform;
	}

	.line {
		position: absolute;
		inset: calc(var(--focus-width) / 2);
		inline-size: calc(100% - var(--focus-width));
		block-size: calc(100% - var(--focus-width));
		overflow: visible;
	}

	.dashes {
		fill: none;
		stroke: var(--sift-accent);
		stroke-width: var(--focus-width);
		stroke-dasharray: calc(var(--march-dash) * 0.6) calc(var(--march-dash) * 0.4);
		rx: max(0px, calc(var(--edge-radius) - var(--focus-width) / 2));
	}

	.moving .dashes {
		animation: march var(--dur-march) linear infinite;
	}
</style>
