<script lang="ts">
	import { onMount, tick } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import ActionRow from './ActionRow.svelte';
	import SettingRow from './SettingRow.svelte';
	import ThemeChoices from './ThemeChoices.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { appearance, IMPORTING_TILES_KEY, UNITS_KEY } from '$lib/theme/appearance.svelte';
	import { CLOCK_KEY, clock } from '$lib/shell/clock.svelte';
	import { unitSystem } from '$lib/shell/measure';
	import TileMarksPicture from './TileMarksPicture.svelte';
	import { TILE_MARKS } from './TileMarksPicture.search';
	import { COPY } from './Appearance.search';
	import PaneLede from './PaneLede.svelte';
	import { tileMarks } from '$lib/grid/tile-marks.svelte';
	import { RATING_SCALE_KEY } from '$lib/library/rating.svelte';
	import { ACCENT_HEX_KEY, ACCENT_SWATCHES_KEY, theme } from '$lib/theme/theme.svelte';
	import SharingLegend, { TILE_SIZE_NOTE } from '$lib/settings-ui/SharingLegend.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import {
		DEFAULT_RAIL_ORDER,
		navItem,
		RAIL_DIVIDER,
		type NavItem
	} from '$lib/components/shell/nav';
	import { rail } from '$lib/components/shell/rail-state.svelte';
	import {
		measure,
		motion,
		setMotionPreference,
		slide,
		type MotionPreference
	} from '$lib/shell/motion.svelte';

	const MOTION_OPTIONS = [
		{ value: 'full', label: 'Full motion', note: 'Panels and menus slide and fade' },
		{
			value: 'system',
			label: 'Same as this device',
			note: "Uses this device's own setting"
		},
		{ value: 'reduce', label: 'Reduced motion', note: 'Panels and menus only fade' }
	];
	import { session } from '$lib/shell/session.svelte';
	import { explainAbsentRows } from '$lib/settings-ui/settings-anchor.svelte';
	import { GREYED } from '$lib/tips/greyed';

	const CUSTOM_ACCENT_IS = 'Use Custom to choose your own accent color.';
	const NONE_SAVED = 'Your custom colors appear here after you save one.';
	$effect(() =>
		explainAbsentRows((key) =>
			key === ACCENT_HEX_KEY
				? { because: CUSTOM_ACCENT_IS, near: 'appearance.theme_accent' }
				: key === ACCENT_SWATCHES_KEY
					? { because: NONE_SAVED, near: 'appearance.theme_accent' }
					: null
		)
	);

	const rows = $derived(
		rail.order
			.map((id) => (id === RAIL_DIVIDER ? RAIL_DIVIDER : navItem(id)))
			.filter((entry): entry is NavItem | typeof RAIL_DIVIDER => entry !== undefined)
			.filter((entry) => entry === RAIL_DIVIDER || !entry.admin || session.isAdmin)
	);

	const isItem = (entry: NavItem | typeof RAIL_DIVIDER): entry is NavItem => entry !== RAIL_DIVIDER;

	const declarations = new SettingsPanel();

	const scaleEntry = $derived(declarations.entry(RATING_SCALE_KEY));

	const RECORD_FIELDS_KEY = 'records.show_every_field';
	const recordFieldsEntry = $derived(declarations.entry(RECORD_FIELDS_KEY));

	const unitsEntry = $derived(declarations.entry(UNITS_KEY));

	const importingTilesEntry = $derived(declarations.entry(IMPORTING_TILES_KEY));

	const clockEntry = $derived(declarations.entry(CLOCK_KEY));

	onMount(() => {
		void appearance.load();
		void theme.load();
		void tileMarks.load();
		void declarations.load();
	});

	async function changeUnits(next: unknown): Promise<void> {
		try {
			await appearance.setUnits(unitSystem(next));
		} catch (error) {
			toasts.show("Sift couldn't save the units", { tone: 'error', failure: error });
		}
	}

	let listEl = $state<HTMLElement | null>(null);
	let carrying = $state<string | null>(null);
	let landed = $state<string | null>(null);

	async function rearrange(change: () => void): Promise<void> {
		const before = measure(listEl?.querySelectorAll('li') ?? []);
		change();
		await tick();
		slide(before);
	}

	function onDragStart(event: DragEvent, id: string): void {
		if (!event.dataTransfer) return;
		carrying = id;
		event.dataTransfer.effectAllowed = 'move';
		event.dataTransfer.setData('text/plain', '');
	}

	function onDragEnd(): void {
		carrying = null;
		landed = null;
	}

	// quirk: A browser refuses a drop unless the last dragenter or dragover where it lands was prevented
	function allowDrop(event: DragEvent): void {
		if (carrying === null) return;
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
	}

	function onDragOver(event: DragEvent, id: string): void {
		if (carrying === null || carrying === id) return;

		const box = (event.currentTarget as HTMLElement).getBoundingClientRect();
		const side = event.clientY > box.top + box.height / 2 ? 'after' : 'before';
		const at = `${id}:${side}`;
		if (landed === at) return;
		landed = at;

		const moving = carrying;
		void rearrange(() => rail.placeBy(moving, id, side));
	}

	function onDrop(event: DragEvent): void {
		if (carrying === null) return;
		event.preventDefault();
		carrying = null;
		landed = null;
	}

	function onRowKeydown(event: KeyboardEvent, id: string): void {
		const direction = event.key === 'ArrowUp' ? -1 : event.key === 'ArrowDown' ? 1 : 0;
		if (direction === 0 || !(event.altKey || event.metaKey)) return;
		event.preventDefault();
		void rearrange(() => rail.nudge(id, direction)).then(() => {
			listEl?.querySelector<HTMLElement>(`[data-row="${id}"]`)?.focus();
		});
	}

	const arranged = $derived(
		rail.hidden.length > 0 || rail.order.join(',') !== DEFAULT_RAIL_ORDER.join(',')
	);
</script>

<PaneLede text={COPY.lede} />

<section>
	<div class="themes"><ThemeChoices /></div>

	<section class="block">
		<SectionHeading>Ratings</SectionHeading>

		{#if scaleEntry}
			<SettingRow
				entry={scaleEntry}
				value={declarations.value(RATING_SCALE_KEY)}
				onchange={(next: unknown) => void declarations.save(RATING_SCALE_KEY, String(next))}
			/>
		{/if}
	</section>

	<section class="block">
		<SectionHeading>Time</SectionHeading>

		{#if clockEntry}
			<SettingRow
				entry={clockEntry}
				value={clock.hours}
				onchange={(next: unknown) => void declarations.save(CLOCK_KEY, String(next))}
			/>
		{/if}
	</section>

	<section class="block">
		<SectionHeading>Motion</SectionHeading>
		<p class="note">Choose how much Sift animates. This only applies to this browser.</p>

		<LabelledRow
			label="Movement"
			help={motion.reduced ? 'Panels and menus only fade.' : 'Panels and menus slide and fade.'}
		>
			<Select
				label="Movement"
				value={motion.preference}
				options={MOTION_OPTIONS}
				onValueChange={(next: string) => setMotionPreference(next as MotionPreference)}
			/>
		</LabelledRow>
	</section>

	<!-- DRESSED BY: .choices (LabelledRow draws no line between the rows of a group of choices) -->
	<section class="block choices">
		<SectionHeading>People details</SectionHeading>
		<p class="note">Choose which details show on a Person's page, and the units for height.</p>

		{#if recordFieldsEntry}
			<SettingRow
				entry={recordFieldsEntry}
				value={declarations.value(RECORD_FIELDS_KEY)}
				onchange={(next: unknown) => void declarations.save(RECORD_FIELDS_KEY, next === true)}
			/>
		{/if}

		{#if unitsEntry}
			<SettingRow
				entry={unitsEntry}
				value={appearance.units}
				onchange={(next: unknown) => void changeUnits(next)}
			/>
		{/if}
	</section>

	<section class="block">
		<SectionHeading id="appearance.tile_marks">{TILE_MARKS.name}</SectionHeading>
		<p class="note">
			Select an icon on the picture to choose when it shows: always, only when you point at a file,
			or never. The warning for missing files always shows.
		</p>

		<TileMarksPicture {declarations} />

		{#if session.isAdmin}
			<SharingLegend />
		{:else}
			<p class="note">{TILE_SIZE_NOTE}</p>
		{/if}
	</section>

	<section class="block">
		<SectionHeading>Importing</SectionHeading>

		{#if importingTilesEntry}
			<SettingRow
				entry={importingTilesEntry}
				value={declarations.value(IMPORTING_TILES_KEY)}
				onchange={(next: unknown) => void declarations.save(IMPORTING_TILES_KEY, next === true)}
			/>
		{/if}
	</section>

	<section class="block">
		<SectionHeading>Sidebar</SectionHeading>
		<p class="note">
			Choose which pages show in the sidebar, and drag them to change their order. Pages below the
			line show at the bottom.
		</p>
		<MoreAbout
			text="You can also edit the sidebar directly. Press and hold a page, or right-click it and choose Edit the sidebar."
		/>
		<p class="note">This only applies to this browser.</p>

		<ul
			class="rows"
			bind:this={listEl}
			ondragenter={allowDrop}
			ondragover={allowDrop}
			ondrop={onDrop}
		>
			{#each rows as entry (isItem(entry) ? entry.id : RAIL_DIVIDER)}
				{#if isItem(entry)}
					<li
						class:carrying={carrying === entry.id}
						ondragover={(event) => onDragOver(event, entry.id)}
					>
						<Tooltip label="Move {entry.label}">
							<Button
								tone="ghost"
								class="handle"
								icon="drag_indicator"
								aria-label="Move {entry.label}"
								data-row={entry.id}
								draggable="true"
								ondragstart={(event) => onDragStart(event, entry.id)}
								ondragend={onDragEnd}
								onkeydown={(event) => onRowKeydown(event, entry.id)}
							/>
						</Tooltip>

						<span class="what">
							<Icon name={entry.icon} size={18} />
							{entry.label}
						</span>
						{#if entry.fixed}
							<span class="always">Always shown</span>
						{:else}
							<Switch
								checked={rail.shows(entry.id)}
								label="Show {entry.label} in the sidebar"
								onCheckedChange={(on) => (on ? rail.show(entry.id) : rail.hide(entry.id))}
							/>
						{/if}
					</li>
				{:else}
					<li class="rule section-label" ondragover={(event) => onDragOver(event, RAIL_DIVIDER)}>
						<span>Bottom of the sidebar</span>
					</li>
				{/if}
			{/each}
		</ul>

		<ActionRow
			id="appearance.sidebar-reset"
			label="Reset the sidebar"
			help="Show every page in the default order."
			action="Reset"
			actionLabel="Reset the sidebar"
			disabled={!arranged}
			why={arranged ? '' : GREYED.sidebarAsStarted}
			onclick={() => rail.reset()}
		/>
	</section>
</section>

<style>
	.themes {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	p {
		margin: 0;
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.block {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-start: var(--space-8);
	}

	.rows {
		display: flex;
		flex-direction: column;
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.rows li {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-block-size: var(--touch-target);
		border-block-end: 1px solid var(--sift-line);
	}

	.rows li:last-child {
		border-block-end: 0;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.rows li {
			position: relative;
			isolation: isolate;
		}

		.rows li :global(.switch) {
			position: static;
		}

		.rows li :global(.switch)::before {
			inset: 0;
		}

		.rows :global(.handle) {
			position: relative;
			z-index: 1;
		}
	}

	.rows li.carrying {
		opacity: 0.4;
	}

	.rows :global(.handle) {
		flex: none;
		margin-inline-start: calc(var(--space-2) * -1);
		color: var(--sift-ink-3);
		cursor: grab;
	}

	.rows li.rule {
		min-block-size: var(--control-height);
		border-block-end: 1px solid var(--sift-line-strong);
	}

	.what {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		margin-inline-end: auto;
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.what :global(.icon) {
		color: var(--sift-ink-3);
	}

	.always {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}
</style>
