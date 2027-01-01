<script lang="ts" module>
	const LONG: Record<string, string> = {
		nw: 'top left corner',
		n: 'top edge',
		ne: 'top right corner',
		e: 'right edge',
		se: 'bottom right corner',
		s: 'bottom edge',
		sw: 'bottom left corner',
		w: 'left edge'
	};
</script>

<script lang="ts">
	/* WHY NOT SHARED: button: the nine elements on the picture below are GRIPS: the corners and edges of the crop rectangle and its middle, positioned by percentage and dragged. */

	import type { Snippet } from 'svelte';
	import {
		GRIPS,
		dragged,
		shaped,
		gripAt,
		gripShift,
		moved,
		type Box,
		type Frame,
		type Grip
	} from '$lib/edit/geometry';

	interface Props {
		frame: Frame;
		box: Box;
		ratio?: number | null;
		called?: string;
		picture: Snippet<[{ width: number; height: number }]>;
	}

	let { frame, box = $bindable(), ratio = null, called = 'rectangle', picture }: Props = $props();

	const NUDGE = 0.01;
	const STRIDE = 0.05;

	const HANDLES: Grip[] = [...GRIPS, 'move'];

	let surface = $state<HTMLElement | null>(null);
	let drawnWidth = $state(0);
	let drawnHeight = $state(0);
	let holding = $state<{
		grip: Grip;
		from: { x: number; y: number };
		box: Box;
		rect: DOMRect;
	} | null>(null);

	function pointIn(event: PointerEvent, rect: DOMRect): { x: number; y: number } {
		const across = rect.width ? (event.clientX - rect.left) / rect.width : 0;
		const down = rect.height ? (event.clientY - rect.top) / rect.height : 0;
		return { x: across * frame.width, y: down * frame.height };
	}

	function take(event: PointerEvent, grip: Grip): void {
		if (!surface || frame.width === 0 || frame.height === 0) return;
		event.stopPropagation();
		const rect = surface.getBoundingClientRect();
		holding = { grip, from: pointIn(event, rect), box, rect };
		(event.currentTarget as Element).setPointerCapture(event.pointerId);
	}

	function move(event: PointerEvent): void {
		if (!holding) return;
		const now = pointIn(event, holding.rect);
		if (holding.grip === 'move') {
			box = moved(holding.box, { x: now.x - holding.from.x, y: now.y - holding.from.y }, frame);
			return;
		}
		box = shaped(dragged(holding.box, holding.grip, now, frame), holding.grip, frame, ratio);
	}

	function release(): void {
		holding = null;
	}

	function nudge(event: KeyboardEvent, grip: Grip): void {
		const share = event.shiftKey ? STRIDE : NUDGE;
		const sign = (more: string, less: string) =>
			event.key === more ? 1 : event.key === less ? -1 : 0;
		const across = sign('ArrowRight', 'ArrowLeft') * share * frame.width;
		const down = sign('ArrowDown', 'ArrowUp') * share * frame.height;
		if (across === 0 && down === 0) return;
		event.preventDefault();
		if (grip === 'move') {
			box = moved(box, { x: across, y: down }, frame);
			return;
		}
		const at = gripAt(grip);
		box = shaped(
			dragged(
				box,
				grip,
				{ x: box.left + at.x * box.width + across, y: box.top + at.y * box.height + down },
				frame
			),
			grip,
			frame,
			ratio
		);
	}

	function percent(value: number, of: number): string {
		return of > 0 ? `${(value / of) * 100}%` : '0%';
	}

	function spoken(grip: Grip): string {
		return grip === 'move' ? `Move the ${called}` : `Move the ${LONG[grip]} of the ${called}`;
	}
</script>

<figure
	class="stage"
	style:aspect-ratio={`${frame.width} / ${frame.height}`}
	style:inline-size={`min(100%, calc(18rem * ${frame.height ? frame.width / frame.height : 1}))`}
	bind:this={surface}
	bind:clientWidth={drawnWidth}
	bind:clientHeight={drawnHeight}
	onpointermove={move}
	onpointerup={release}
	onpointercancel={release}
>
	{@render picture({ width: drawnWidth, height: drawnHeight })}

	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		class="marquee"
		style:left={percent(box.left, frame.width)}
		style:top={percent(box.top, frame.height)}
		style:width={percent(box.width, frame.width)}
		style:height={percent(box.height, frame.height)}
		onpointerdown={(event) => take(event, 'move')}
	>
		{#each HANDLES as grip (grip)}
			<button
				type="button"
				class="grip"
				data-grip={grip}
				style:left={`${gripAt(grip).x * 100}%`}
				style:top={`${gripAt(grip).y * 100}%`}
				style:--shift-x={gripShift(grip).x}
				style:--shift-y={gripShift(grip).y}
				aria-label={spoken(grip)}
				onpointerdown={(event) => take(event, grip)}
				onkeydown={(event) => nudge(event, grip)}
			></button>
		{/each}
	</div>
</figure>

<style>
	.stage {
		position: relative;
		margin: 0;
		margin-inline: auto;
		overflow: hidden;
		border-radius: var(--radius-lg);
		background: var(--sift-surface-3);
		touch-action: none;
		user-select: none;
	}

	.marquee {
		position: absolute;
		box-sizing: border-box;
		border: 1px solid var(--sift-ink);
		box-shadow: 0 0 0 9999px var(--sift-crop-veil);
		cursor: move;
	}

	.grip {
		position: absolute;
		display: block;
		inline-size: 22px;
		block-size: 22px;
		padding: 0;
		translate: var(--shift-x, -50%) var(--shift-y, -50%);
		border: 0;
		border-radius: var(--radius-sm);
		background: transparent;
		cursor: grab;
	}

	.grip:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.grip[data-grip='move'] {
		cursor: move;
	}

	.grip[data-grip='nw'],
	.grip[data-grip='se'] {
		cursor: nwse-resize;
	}

	.grip[data-grip='ne'],
	.grip[data-grip='sw'] {
		cursor: nesw-resize;
	}

	.grip[data-grip='n'],
	.grip[data-grip='s'] {
		cursor: ns-resize;
	}

	.grip[data-grip='e'],
	.grip[data-grip='w'] {
		cursor: ew-resize;
	}
</style>
