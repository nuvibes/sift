<script lang="ts">
	/* NOT ON THE GALLERY: the sidebar is a singleton the layout already renders, and it reads the current address to say where you are. */

	import Button from '$lib/components/common/Button.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import Separator from '$lib/components/common/Separator.svelte';
	import TargetEdge from '$lib/components/common/TargetEdge.svelte';
	import { carriesALink, readLink } from '$lib/components/common/drag-assign.svelte';
	import { fetchOnto } from '$lib/library/aimed-drop.svelte';
	import { capture } from '$lib/capture/capture.svelte';
	import { tick } from 'svelte';
	import { page } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import Logo from '$lib/components/Logo.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { measure, move, slide } from '$lib/shell/motion.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { openSettingsInstead } from '$lib/settings-ui/settings-view';
	import { rail, type RailRegion } from './rail-state.svelte';
	import { isActive, navItem, RAIL_DIVIDER, type NavItem } from './nav';
	import { DESK_WIDTH } from '$lib/components/common/phone-width.svelte';
	import {
		currentTurboMode,
		TURBO_MODE_COPY,
		turboModeHeading,
		turboModeTip,
		leafDimmed,
		pressTurboMode
	} from './turbo-mode';
	import { GREYED } from '$lib/tips/greyed';

	const NARROW_RAIL = `${DESK_WIDTH} and (max-width: 1023px)`;

	let narrow = $state(false);
	if (typeof matchMedia === 'function') {
		const media = matchMedia(NARROW_RAIL);
		narrow = media.matches;
		media.addEventListener('change', (event) => (narrow = event.matches));
	}

	const tight = $derived(narrow || rail.collapsed);
	const pathname = $derived(page.url.pathname);

	const settingsWorking = $derived(imports.working > 0);

	const turboMode = $derived(currentTurboMode(session.isAdmin));
	let pressing = false;

	async function press(): Promise<void> {
		if (pressing) return;
		pressing = true;
		try {
			await pressTurboMode(turboMode !== 'full');
		} finally {
			pressing = false;
		}
	}

	const DOWNLOAD_STATUS_LABEL = {
		none: '',
		success: ', a download finished',
		error: ', a download failed'
	} as const;

	const drawn = $derived(
		rail.order
			.filter((id) => id === RAIL_DIVIDER || rail.shows(id))
			.map((id) => (id === RAIL_DIVIDER ? RAIL_DIVIDER : navItem(id)))
			.filter((entry): entry is NavItem | typeof RAIL_DIVIDER => entry !== undefined)
			.filter((entry) => entry === RAIL_DIVIDER || !entry.admin || session.isAdmin)
	);

	const split = $derived(drawn.indexOf(RAIL_DIVIDER));
	const isItem = (entry: NavItem | typeof RAIL_DIVIDER): entry is NavItem => entry !== RAIL_DIVIDER;
	const above = $derived(drawn.slice(0, split === -1 ? drawn.length : split).filter(isItem));
	const below = $derived(split === -1 ? [] : drawn.slice(split + 1).filter(isItem));

	let railEl = $state<HTMLElement | null>(null);

	let reflowing = false;

	async function rearrange(change: () => void): Promise<void> {
		if (reflowing) {
			change();
			return;
		}
		reflowing = true;
		const rows = railEl?.querySelectorAll('.row') ?? [];

		const before = measure(rows);
		change();
		await tick();
		slide(before);
		setTimeout(() => (reflowing = false), REFLOW_MS);
	}

	function pop(element: Element): void {
		void move(element, { opacity: [0, 1], scale: [0.6, 1] }, { pace: 'fast', spring: true });
	}

	const REFLOW_MS = 180;

	let carrying = $state<string | null>(null);

	function startEditing(): void {
		rail.hold();
		rail.editing = true;
	}

	function cancelEditing(): void {
		rail.revert();
		rail.editing = false;
		carrying = null;
		heldOpen = false;
	}

	function stopEditing(): void {
		rail.settle();
		rail.editing = false;
		carrying = null;
		heldOpen = false;
	}

	$effect(() => {
		void pathname;
		stopEditing();
	});

	const HOLD_MS = 450;

	let holdTimer: ReturnType<typeof setTimeout> | undefined;
	let heldOpen = false;

	function pressStart(event: PointerEvent): void {
		if (event.pointerType !== 'mouse' || rail.editing) return;
		clearTimeout(holdTimer);
		holdTimer = setTimeout(() => {
			heldOpen = true;
			startEditing();
		}, HOLD_MS);
	}

	function pressEnd(): void {
		clearTimeout(holdTimer);
	}

	$effect(() => () => clearTimeout(holdTimer));

	function onRowClick(event: MouseEvent, item: NavItem): void {
		if (heldOpen) {
			heldOpen = false;
			event.preventDefault();
			return;
		}
		if (rail.editing) {
			event.preventDefault();
			return;
		}
		if (item.panel) openSettingsInstead(event);
	}

	function onRowKeydown(event: KeyboardEvent, item: NavItem): void {
		if (!rail.editing) return;

		if (event.key === 'Escape') {
			event.preventDefault();
			stopEditing();
			return;
		}

		const direction = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0;
		if (direction === 0) return;

		event.preventDefault();
		void rearrange(() => rail.nudge(item.id, direction)).then(() => {
			railEl?.querySelector<HTMLElement>(`[data-rail-row="${item.id}"]`)?.focus();
		});
	}

	function onDragStart(event: DragEvent, item: NavItem): void {
		if (!rail.editing || !event.dataTransfer) return;
		carrying = item.id;
		decidedAt = null;
		event.dataTransfer.effectAllowed = 'move';
		event.dataTransfer.setData('text/plain', '');
	}

	function onDragEnd(): void {
		carrying = null;
		landed = null;
		decidedAt = null;
		pendingRegion = null;
		overZone = null;
	}

	function allowDrop(event: DragEvent): void {
		if (carrying === null) return;
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
	}

	let landed = $state<string | null>(null);

	let decidedAt: number | null = null;

	const TRAVEL = 16;

	function handMoved(y: number): boolean {
		return decidedAt === null || Math.abs(y - decidedAt) >= TRAVEL;
	}

	let takingALink = $state<string | null>(null);

	const TAKES_A_LINK: ReadonlySet<string> = new Set(['favorites', 'downloads']);

	function takesALink(item: NavItem, event: DragEvent): boolean {
		return session.isAdmin && TAKES_A_LINK.has(item.id) && carriesALink(event);
	}

	function linkOver(event: DragEvent, item: NavItem): boolean {
		if (!takesALink(item, event)) return false;
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'link';
		takingALink = item.id;
		return true;
	}

	function linkOut(event: DragEvent, item: NavItem) {
		if (takingALink !== item.id) return;
		const entering = event.relatedTarget;
		const row = event.currentTarget;
		if (row instanceof Node && entering instanceof Node && row.contains(entering)) return;
		takingALink = null;
	}

	function dragOverRow(event: DragEvent, item: NavItem): void {
		if (linkOver(event, item)) return;
		allowDrop(event);
		if (carrying === null) return;

		event.stopPropagation();
		pendingRegion = null;
		overZone = null;
		if (carrying === item.id) return;

		const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
		const middle = box.top + box.height / 2;
		const band = box.height * 0.25;
		if (Math.abs(event.clientY - middle) < band) return;

		const side = event.clientY > middle ? 'after' : 'before';

		if (!rail.wouldMove(carrying, item.id, side)) return;

		const at = `${item.id}:${side}`;
		if (landed === at) return;
		if (!handMoved(event.clientY)) return;
		landed = at;
		decidedAt = event.clientY;

		const moving = carrying;
		void rearrange(() => rail.placeBy(moving, item.id, side));
	}

	let overZone = $state<RailRegion | null>(null);

	let pendingRegion: RailRegion | null = null;

	function regionAt(y: number): RailRegion | null {
		const band = railEl?.querySelector('.zone.between');
		if (!band) return null;
		const box = band.getBoundingClientRect();
		if (y < box.top) return 'above';
		if (y > box.bottom) return 'below';
		return 'middle';
	}

	function dragOverRail(event: DragEvent): void {
		allowDrop(event);
		if (carrying === null) return;
		const region = regionAt(event.clientY);
		if (region === null) return;
		overZone = region;
		pendingRegion = region;
		landed = `region:${region}`;
	}

	function leaveRail(event: DragEvent): void {
		const entering = event.relatedTarget;
		if (entering instanceof Node && railEl?.contains(entering)) return;
		overZone = null;
	}

	function endDrop(event: DragEvent, item?: NavItem): void {
		takingALink = null;
		if (item && takesALink(item, event)) {
			const url = readLink(event);
			if (url) {
				event.preventDefault();
				event.stopPropagation();
				if (item.id === 'favorites') void fetchOnto(url, 'favorite', null, 'Favorites');
				else void capture.handleDrop(event.dataTransfer as DataTransfer);
			}
			return;
		}
		if (carrying === null) return;
		event.preventDefault();
		event.stopPropagation();

		if (pendingRegion !== null) {
			const moving = carrying;
			const region = pendingRegion;
			void rearrange(() => rail.placeInRegion(moving, region));
		}

		carrying = null;
		landed = null;
		decidedAt = null;
		pendingRegion = null;
		overZone = null;
	}
</script>

{#snippet navLink(item: NavItem)}
	{@const active = isActive(item.href, pathname)}
	{@const isDownloads = item.id === 'downloads'}
	{@const downloadStatus = isDownloads ? imports.downloadStatus : 'none'}
	{@const downloadsActive = isDownloads && imports.downloading > 0}
	{@const cookiesWanted = isDownloads ? imports.cookiesWanted : 0}
	{@const turning = item.id === 'settings' && settingsWorking}
	{#snippet link()}
		<a
			href={item.href}
			class="item"
			class:active
			aria-current={active ? 'page' : undefined}
			data-rail-row={item.id}
			data-tip="rail-{item.id}"
			aria-label={isDownloads
				? `${item.label}${downloadsActive ? ', downloading' : ''}${DOWNLOAD_STATUS_LABEL[downloadStatus]}${
						cookiesWanted > 0 ? `, ${cookiesWanted} waiting for cookies` : ''
					}`
				: item.label}
			draggable={rail.editing}
			onclick={(event) => onRowClick(event, item)}
			onkeydown={(event) => onRowKeydown(event, item)}
			onpointerdown={pressStart}
			onpointerup={pressEnd}
			onpointerleave={pressEnd}
			onpointercancel={pressEnd}
			ondragstart={(event) => onDragStart(event, item)}
			ondragend={onDragEnd}
		>
			<span class="glyph" class:working={turning}>
				<Icon name={item.icon} filled={active} size={20} />
				{#if downloadStatus !== 'none'}
					<span class="status status-{downloadStatus}" aria-hidden="true"></span>
				{/if}
			</span>
			<span class="label">{item.label}</span>
			{#if cookiesWanted > 0 && !tight}
				<span class="wanted" aria-hidden="true">{cookiesWanted}</span>
			{/if}
		</a>
	{/snippet}

	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div
		class="row"
		class:carrying={carrying === item.id}
		class:taking={takingALink === item.id}
		data-drop-zone={session.isAdmin && TAKES_A_LINK.has(item.id) ? 'link' : undefined}
		ondragover={(event) => dragOverRow(event, item)}
		ondragenter={(event) => void linkOver(event, item)}
		ondragleave={(event) => linkOut(event, item)}
		ondrop={(event) => endDrop(event, item)}
	>
		{#if takingALink === item.id}
			<TargetEdge radius="md" layer={1} />
		{/if}
		<ContextMenu label="{item.label} row" triggerClass="trigger">
			{#snippet items()}
				{#if item.verbs}
					<ContextMenuGroup>
						<VerbMenuItems verbs={item.verbs(imports)} ids={[]} />
					</ContextMenuGroup>
				{/if}
				<ContextMenuGroup>
					{#if rail.editing}
						<ContextMenuItem label="Done" icon="check" onselect={stopEditing} />
					{:else}
						<ContextMenuItem
							label="Edit the sidebar"
							icon="drag_indicator"
							onselect={startEditing}
						/>
					{/if}
					<ContextMenuItem
						label="Move up"
						icon="arrow_upward"
						onselect={() => void rearrange(() => rail.nudge(item.id, -1))}
					/>
					<ContextMenuItem
						label="Move down"
						icon="arrow_downward"
						onselect={() => void rearrange(() => rail.nudge(item.id, 1))}
					/>
					<ContextMenuItem
						label="Hide"
						icon="visibility_off"
						disabled={item.fixed}
						why={item.fixed ? GREYED.settingsStays : ''}
						onselect={() => void rearrange(() => rail.hide(item.id))}
					/>
				</ContextMenuGroup>
			{/snippet}

			{#if rail.iconsOnly && !rail.editing}
				<Tooltip label={item.label} placement="right" stretch>
					{@render link()}
				</Tooltip>
			{:else}
				{@render link()}
			{/if}
		</ContextMenu>

		{#if rail.editing && !item.fixed}
			<span class="put-away-at">
				<Tooltip label="Hide {item.label}">
					<Button
						tone="ghost"
						shape="circle"
						class="put-away"
						icon="close"
						aria-label="Hide {item.label}"
						onclick={() => void rearrange(() => rail.hide(item.id))}
						{@attach pop}
					/>
				</Tooltip>
			</span>
		{/if}
	</div>
{/snippet}

<nav
	id="main-rail"
	class="rail"
	class:collapsed={tight}
	class:editing={rail.editing}
	class:carrying={carrying !== null}
	aria-label="Main"
	bind:this={railEl}
	ondragenter={allowDrop}
	ondragover={dragOverRail}
	ondragleave={leaveRail}
	ondrop={endDrop}
>
	<Scroller fill>
		<div class="rail-body">
			<a href="/browse" class="brand" aria-label="Sift, home">
				<Logo variant={tight ? 'mark' : 'lockup'} height={tight ? 30 : 48} />
			</a>

			<!-- svelte-ignore a11y_no_static_element_interactions -->
			<div class="group" class:zoned={rail.editing} class:over={overZone === 'above'}>
				{#each above as item (item.id)}
					{@render navLink(item)}
				{/each}
			</div>

			{#if rail.editing}
				<!-- svelte-ignore a11y_no_static_element_interactions -->
				<div class="zone between" class:over={overZone === 'middle'}></div>
			{/if}

			<!-- svelte-ignore a11y_no_static_element_interactions -->
			<div class="group footer" class:zoned={rail.editing} class:over={overZone === 'below'}>
				{#if session.isAdmin && !rail.editing}
					<div class="turbo-mode">
						{#if turboMode !== null}
							<Hint
								heading={turboModeHeading(turboMode)}
								sentence={turboModeTip(turboMode)}
								placement="right"
							>
								<Button
									tone="ghost"
									shape="circle"
									class={leafDimmed(turboMode) ? 'rail-turbo-mode dimmed' : 'rail-turbo-mode'}
									icon={turboMode === 'full' ? 'bolt_boost' : 'energy_savings_leaf'}
									iconSize={20}
									iconFilled
									aria-label={TURBO_MODE_COPY.name}
									pressed={turboMode === 'full'}
									onclick={() => void press()}
								/>
							</Hint>
						{/if}
					</div>
				{/if}
				<Separator class="rail-rule" />
				{#each below as item (item.id)}
					{@render navLink(item)}
				{/each}

				{#if rail.editing}
					<Button class="cancel" onclick={cancelEditing}>Cancel</Button>
					<Button tone="primary" class="done" onclick={stopEditing} {@attach pop}>Done</Button>
				{/if}
			</div>
		</div>
	</Scroller>
</nav>

<style>
	.glyph {
		display: grid;
		place-items: center;
		position: relative;
	}

	.status {
		position: absolute;
		inset-block-start: -2px;
		inset-inline-end: -2px;
		inline-size: var(--space-2);
		block-size: var(--space-2);
		border-radius: var(--radius-full);
		border: 1.5px solid var(--sift-surface-1);
		box-sizing: content-box;
	}

	.wanted {
		margin-inline-start: auto;
		color: var(--sift-warn);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.status-success {
		background: var(--sift-ok);
	}

	.status-error {
		background: var(--sift-bad);
	}

	.turbo-mode {
		display: flex;
		padding-block-end: var(--space-2);
		min-block-size: calc(var(--control-height) + var(--space-2));
	}

	.rail.collapsed .turbo-mode {
		justify-content: center;
	}

	.turbo-mode.turbo-mode :global(.btn.ghost.rail-turbo-mode),
	.turbo-mode.turbo-mode :global(.btn.ghost.rail-turbo-mode:hover:not(:disabled)) {
		color: var(--sift-ok);
	}

	.turbo-mode.turbo-mode :global(.btn.ghost.rail-turbo-mode.dimmed .icon) {
		opacity: var(--disabled-opacity);
	}

	.turbo-mode.turbo-mode :global(.btn.ghost.rail-turbo-mode[aria-pressed='true']),
	.turbo-mode.turbo-mode
		:global(.btn.ghost.rail-turbo-mode[aria-pressed='true']:hover:not(:disabled)) {
		--btn-ground: transparent;
		color: var(--sift-warn);
	}

	.glyph.working {
		animation: turn var(--dur-loop) linear infinite;
	}

	:global(:root[data-motion='reduce']) .glyph.working {
		animation: none;
		color: var(--sift-accent-text);
	}

	.rail {
		grid-area: rail;
		width: var(--rail-width);
		transition: width var(--dur-slow) var(--ease);
		pointer-events: auto;
		min-block-size: 100%;
		block-size: 100%;
	}

	.rail-body {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		padding: var(--space-3) var(--space-3) 0;
		flex: 1 0 auto;
	}

	.rail-body::after {
		content: '';
		flex: 1000 0 0;
		max-block-size: calc(var(--space-3) - var(--space-1));
		overflow: hidden;
	}

	:global(:root[data-motion='reduce']) .rail {
		transition: none;
	}

	.brand {
		display: flex;
		align-items: center;
		padding-inline: var(--space-2);
		margin-bottom: var(--space-2);
		flex: none;
	}

	.group {
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
	}

	.group:not(.footer) {
		flex: 1 0 auto;
	}

	.footer {
		flex: none;
		padding-top: var(--space-3);
	}

	.zone,
	.group.zoned {
		border: 1px dashed var(--sift-line);
		border-radius: var(--radius-md);
		padding: var(--space-2);
		margin-inline: calc(var(--space-2) * -1);
		transition:
			border-color var(--dur-fast) var(--ease),
			background-color var(--dur-fast) var(--ease),
			scale var(--dur-fast) var(--ease);
	}

	.zone.over,
	.group.zoned.over {
		border-color: var(--sift-accent);
		border-style: solid;
		background-color: color-mix(in oklab, var(--sift-accent) 12%, transparent);
	}

	.zone.between {
		flex: none;
		block-size: var(--space-10);
		margin-block: var(--space-1);
		transition:
			border-color var(--dur-fast) var(--ease),
			background-color var(--dur-fast) var(--ease),
			scale var(--dur-fast) var(--ease);
	}

	.zone.between.over {
		scale: 1.02 1.15;
	}

	:global(:root[data-motion='reduce']) .zone.between.over {
		scale: none;
	}

	.rail.editing :global(.cancel) {
		inline-size: 100%;
		margin-block-end: var(--space-2);
	}

	.group :global(.rail-rule) {
		inline-size: auto;
		margin: var(--space-3) var(--space-2);
		background: var(--sidebar-border);
	}

	.row {
		position: relative;
		display: flex;
		width: 100%;
		flex: none;
	}

	.row :global(.trigger) {
		width: 100%;
	}

	.item {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		width: 100%;
		height: var(--rail-row);
		padding-inline: var(--space-2);
		border-radius: var(--radius-md);
		color: var(--sidebar-foreground);
		text-decoration: none;
		font: var(--text-body);
		white-space: nowrap;
		user-select: none;
		position: relative;
		transition:
			background-color var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	.item:hover {
		background: var(--accent);
		color: var(--accent-foreground);
	}

	.item.active {
		background: var(--sidebar-accent);
		color: var(--sidebar-accent-foreground);
	}

	.item.active::before {
		content: '';
		position: absolute;
		left: calc(var(--space-2) * -1);
		top: 50%;
		translate: 0 -50%;
		width: var(--marker-bar-width);
		height: var(--space-5);
		border-radius: var(--radius-sm);
		background: var(--sidebar-primary);
	}

	.rail.editing .item {
		cursor: grab;
	}

	.rail.editing .row {
		animation:
			wiggle-turn var(--dur-wiggle) linear infinite,
			wiggle-shift var(--dur-jostle) linear infinite;
	}

	.rail.editing .row:nth-child(3n + 1) {
		animation-delay: calc(var(--dur-wiggle) * -0.31), calc(var(--dur-jostle) * -0.57);
	}

	.rail.editing .row:nth-child(3n + 2) {
		animation-delay: calc(var(--dur-wiggle) * -0.65), calc(var(--dur-jostle) * -0.14);
	}

	.rail.editing .row:nth-child(3n) {
		animation-delay: calc(var(--dur-wiggle) * -0.15), calc(var(--dur-jostle) * -0.78);
	}

	.rail.editing.carrying .row {
		animation: none;
	}

	:global(:root[data-motion='reduce']) .rail.editing .row {
		animation: none;
	}

	.row.carrying {
		opacity: 0.4;
	}

	.row.taking {
		border-radius: var(--radius-md);
		background: var(--sift-accent-wash);
	}

	.row .put-away-at {
		position: absolute;
		inset-block-start: -2px;
		inset-inline-end: -2px;
	}

	.row :global(.put-away) {
		inline-size: var(--space-5);
		block-size: var(--space-5);
		border: 1.5px solid var(--sidebar);
		background: var(--sift-surface-4);
		color: var(--sift-ink);
	}

	.row :global(.put-away:hover) {
		background: var(--sift-bad);
		color: var(--destructive-foreground);
	}

	.rail :global(.done) {
		inline-size: 100%;
		block-size: var(--rail-row);
		margin-block-start: var(--space-2);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.rail {
			display: none;
		}
	}

	.rail.collapsed {
		width: var(--rail-width-collapsed);
	}

	.rail.collapsed .rail-body {
		align-items: center;
	}

	.rail.collapsed .label {
		display: none;
	}

	.rail.collapsed .item {
		justify-content: center;
		width: var(--space-10);
		padding-inline: 0;
	}

	.rail.collapsed .row,
	.rail.collapsed .row :global(.trigger),
	.rail.collapsed :global(.done),
	.rail.collapsed :global(.cancel) {
		width: var(--space-10);
	}

	.rail.collapsed .brand {
		padding-inline: 0;
	}
</style>
