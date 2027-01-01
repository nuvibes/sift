<script lang="ts" module>
	export function keptLabel(colour: string, worn: 'darker' | 'lighter' | 'softer' | null): string {
		if (worn === 'darker') return `${colour}, shown darker so it's easy to see on this background`;
		if (worn === 'lighter')
			return `${colour}, shown lighter so it's easy to see on this background`;
		if (worn === 'softer') return `${colour}, shown softer so it's easy to see on this background`;
		return colour;
	}
</script>

<script lang="ts">
	import ChoiceCard from '$lib/components/common/ChoiceCard.svelte';
	import ChoiceGroup from '$lib/components/common/ChoiceGroup.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ColorPicker from '$lib/components/common/ColorPicker.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import Popover from '$lib/components/common/Popover.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import type { DerivedSwatch } from '$lib/components/common/ColorPicker.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import {
		BASES,
		BODY_FACES,
		CUSTOM_ACCENT,
		DEFAULT_CHOICE,
		DISPLAY_FACES,
		NAMED_ACCENTS,
		PAIRINGS,
		pairingKey,
		pairingOf,
		theme,
		wornAs,
		type Accent,
		type Base,
		type BodyFace,
		type DisplayFace,
		type Pairing
	} from '$lib/theme/theme.svelte';
	import { wornDifferently } from '$lib/theme/accent';
	import { GREYED } from '$lib/tips/greyed';

	const BASE_LABELS: Record<Base, string> = {
		obsidian: 'Obsidian',
		midnight: 'Midnight',
		graphite: 'Graphite',
		chrome: 'Chrome'
	};
	const BASE_NOTES: Record<Base, string> = {
		obsidian: 'Pure black, with slightly lighter cards. The darkest of the four.',
		midnight: 'Almost black, with a hint of blue. The default.',
		graphite: 'A neutral gray, darker than Chrome.',
		chrome: 'A cool, neutral gray. The lightest of the four.'
	};
	const ACCENT_LABELS: Record<Accent, string> = {
		blue: 'Blue',
		magenta: 'Magenta',
		red: 'Red',
		gold: 'Gold',
		green: 'Green',
		cyan: 'Cyan',
		custom: 'Custom'
	};
	const MAIN_LABELS: Record<DisplayFace, string> = {
		archivo: 'Archivo',
		'space-grotesk': 'Space Grotesk',
		'geist-mono': 'Geist Mono',
		manrope: 'Manrope',
		'jetbrains-mono': 'JetBrains Mono'
	};
	const SECOND_LABELS: Record<BodyFace, string> = {
		'instrument-sans': 'Instrument Sans',
		inter: 'Inter',
		geist: 'Geist',
		'public-sans': 'Public Sans',
		sora: 'Sora',
		'dm-sans': 'DM Sans'
	};
	const MAIN_OPTIONS = DISPLAY_FACES.map((face) => ({ value: face, label: MAIN_LABELS[face] }));
	const SECOND_OPTIONS = BODY_FACES.map((face) => ({ value: face, label: SECOND_LABELS[face] }));

	const PAIRING_NOTES: Record<string, string> = {
		'archivo+instrument-sans': 'Clean and compact. The default.',
		'space-grotesk+inter': 'A distinctive heading font with an easy-to-read text font.',
		'geist-mono+geist': 'Monospace headings with a technical look.',
		'manrope+public-sans': 'Rounded, geometric headings with a simple text font.',
		'space-grotesk+dm-sans':
			'The same headings with a softer, rounder text font. Numbers use the heading font.',
		'jetbrains-mono+sora': 'Square monospace headings with a wide text font.'
	};
	const pairingName = (one: Pairing) =>
		`${MAIN_LABELS[one.display]} and ${SECOND_LABELS[one.body]}`;

	const chosenPairing = $derived(pairingOf(theme.faceDisplay, theme.faceBody));
	const pairing = $derived(chosenPairing ? pairingKey(chosenPairing) : '');

	const isDefault = (part: 'base' | 'accent' | 'faceDisplay' | 'faceBody', option: string) =>
		DEFAULT_CHOICE[part] === option;

	async function saved(work: Promise<void>): Promise<void> {
		try {
			await work;
		} catch (error) {
			toasts.show("Sift couldn't save that setting", { tone: 'error', failure: error });
		}
	}
	const chooseBase = (value: Base) => void saved(theme.set('base', value));
	const chooseAccent = (value: Accent) => void saved(theme.set('accent', value));
	const chooseColour = (value: string) => void saved(theme.set('accentHex', value));

	function opened(open: boolean): void {
		if (open && theme.accent !== CUSTOM_ACCENT) chooseAccent(CUSTOM_ACCENT);
	}

	const DERIVED: DerivedSwatch[] = [
		{ name: 'Fill', colour: 'var(--sift-accent)' },
		{ name: 'Text', colour: 'var(--sift-accent-text)' },
		{ name: 'Tint', colour: 'var(--sift-accent-bg)' }
	];
	const keptColours = $derived.by(() => {
		void theme.base;
		return theme.swatches.map((colour) => {
			const worn = wornAs(colour)?.accent ?? colour;
			return { colour, worn, label: keptLabel(colour, wornDifferently(colour, worn)) };
		});
	});

	const keptNow = $derived(theme.swatches.includes(theme.accentHex));

	let keepSaid = $state('');

	const FULL = 'You can save up to ten colors. Remove one to save another.';

	async function keepIt(): Promise<void> {
		try {
			const came = await theme.keep();
			keepSaid = came === 'full' ? FULL : '';
		} catch (error) {
			toasts.show("Sift couldn't save that color", { tone: 'error', failure: error });
		}
	}

	async function unkeep(colour: string): Promise<void> {
		keepSaid = '';
		try {
			const at = await theme.unkeep(colour);
			if (at < 0) return;
			toasts.show(`Removed ${colour} from your saved colors`, {
				action: { label: 'Undo', run: () => void saved(theme.keepAt(colour, at)) }
			});
		} catch (error) {
			toasts.show("Sift couldn't remove that color", { tone: 'error', failure: error });
		}
	}

	const wear = (colour: string) => void saved(theme.wear(colour));
	const move = (colour: string, by: -1 | 1) => void saved(theme.move(colour, by));

	function byKey(event: KeyboardEvent, colour: string): void {
		if (event.key !== 'Delete' && event.key !== 'Backspace') return;
		event.preventDefault();
		void unkeep(colour);
	}

	const chooseMain = (value: DisplayFace) => void saved(theme.set('faceDisplay', value));
	const chooseSecond = (value: BodyFace) => void saved(theme.set('faceBody', value));

	async function choosePairing(key: string): Promise<void> {
		const chosen = PAIRINGS.find((one) => pairingKey(one) === key);
		if (!chosen) return;
		await saved(theme.set('faceDisplay', chosen.display));
		await saved(theme.set('faceBody', chosen.body));
	}
</script>

<section class="block" aria-busy={!theme.loaded || undefined}>
	<SectionHeading id="appearance.theme_base">Background</SectionHeading>

	<ChoiceGroup
		label="Background"
		layout={phoneWidth.yes ? 'swatches' : 'grid'}
		value={theme.base}
		onchange={(next) => chooseBase(next as Base)}
	>
		{#each BASES as option (option)}
			<ChoiceCard
				name={BASE_LABELS[option]}
				value={option}
				aside={isDefault('base', option) && !phoneWidth.yes ? '(default)' : undefined}
				note={phoneWidth.yes ? undefined : BASE_NOTES[option]}
			>
				{#snippet preview()}
					<span class="sample" data-base={option}>
						<span class="sample-card"></span>
						<span class="sample-accent"></span>
					</span>
				{/snippet}
			</ChoiceCard>
		{/each}
	</ChoiceGroup>
	{#if phoneWidth.yes}
		<p class="chosen-note">
			{BASE_NOTES[theme.base]}
			{#if isDefault('base', theme.base)}<span class="default">(default)</span>{/if}
		</p>
	{/if}
</section>

<section class="block" aria-busy={!theme.loaded || undefined}>
	<SectionHeading id="appearance.theme_accent">Accent</SectionHeading>

	<div class="accents" role="radiogroup" aria-label="Accent color">
		{#each NAMED_ACCENTS as option (option)}
			<Pressable
				role="radio"
				class="accent"
				feedback="wash"
				radius="full"
				data-accent={option}
				aria-checked={theme.accent === option}
				onclick={() => chooseAccent(option)}
			>
				<span class="dot"></span>
				<span class="accent-name">{ACCENT_LABELS[option]}</span>
				{#if isDefault('accent', option)}<span class="default">(default)</span>{/if}
			</Pressable>
		{/each}

		<Popover onOpenChange={opened} side="bottom" align="start" label="Custom accent color">
			{#snippet trigger({ props })}
				<Pressable
					{...props}
					role="radio"
					aria-haspopup={undefined}
					aria-expanded={undefined}
					class="accent"
					feedback="wash"
					radius="full"
					aria-checked={theme.accent === CUSTOM_ACCENT}
				>
					<span class="dot rainbow"></span>
					<span class="accent-name">{ACCENT_LABELS[CUSTOM_ACCENT]}</span>
				</Pressable>
			{/snippet}

			<ColorPicker
				label="Accent color"
				value={theme.accentHex}
				swatches={DERIVED}
				oninput={(colour) => theme.preview(colour)}
				onchange={chooseColour}
			/>

			<div class="keep">
				{#if keptNow}
					<Button tone="ghost" icon="close" onclick={() => void unkeep(theme.accentHex)}>
						Remove from saved colors
					</Button>
				{:else}
					<Button icon="save" onclick={() => void keepIt()}>Save this color</Button>
				{/if}
				{#if keepSaid}<p class="keep-said" role="status">{keepSaid}</p>{/if}
			</div>
		</Popover>
	</div>

	{#if keptColours.length > 0}
		<div class="kept-line">
			<div
				id="appearance.theme_accent_swatches"
				class="accents kept"
				role="radiogroup"
				aria-label="Saved colors"
			>
				{#each keptColours as one, index (one.colour)}
					<ContextMenu label="Saved color {one.colour}" triggerClass="saved-dot-trigger">
						<Tooltip label={one.label}>
							<Pressable
								role="radio"
								class="accent"
								feedback="wash"
								radius="full"
								aria-label={one.colour}
								aria-checked={theme.custom && theme.accentHex === one.colour}
								onclick={() => wear(one.colour)}
								onkeydown={(event: KeyboardEvent) => byKey(event, one.colour)}
							>
								<span class="dot" style:background-color={one.worn}></span>
							</Pressable>
						</Tooltip>

						{#snippet items()}
							{@render keptRows(one.colour, index)}
						{/snippet}
					</ContextMenu>
				{/each}
			</div>
			{#if phoneWidth.yes && keptNow}
				<MenuButton label="Saved color {theme.accentHex}">
					{@render keptRows(theme.accentHex, theme.swatches.indexOf(theme.accentHex))}
				</MenuButton>
			{/if}
		</div>
	{/if}

	{#snippet keptRows(colour: string, index: number)}
		<ContextMenuGroup>
			<ContextMenuItem
				label="Move left"
				icon="arrow_back"
				disabled={index === 0}
				why={index === 0 ? GREYED.isFirst : ''}
				onselect={() => move(colour, -1)}
			/>
			<ContextMenuItem
				label="Move right"
				icon="arrow_forward"
				disabled={index === keptColours.length - 1}
				why={index === keptColours.length - 1 ? GREYED.isLast : ''}
				onselect={() => move(colour, 1)}
			/>
		</ContextMenuGroup>
		<ContextMenuGroup>
			<ContextMenuItem
				label="Remove"
				icon="close"
				destructive
				onselect={() => void unkeep(colour)}
			/>
		</ContextMenuGroup>
	{/snippet}
</section>

<section class="block" aria-busy={!theme.loaded || undefined}>
	<SectionHeading id="appearance.theme_face_display">Font</SectionHeading>

	<ChoiceGroup label="Font pairing" value={pairing} onchange={(next) => void choosePairing(next)}>
		{#each PAIRINGS as option (pairingKey(option))}
			<ChoiceCard
				name={pairingName(option)}
				value={pairingKey(option)}
				aside={isDefault('faceDisplay', option.display) && isDefault('faceBody', option.body)
					? '(default)'
					: undefined}
				note={PAIRING_NOTES[pairingKey(option)]}
			>
				{#snippet preview()}
					<span class="face-sample" data-face-display={option.display} data-face-body={option.body}>
						<span class="face-display">Sift</span>
						<span class="face-data">01:23:45 – 1.4 GB</span>
					</span>
				{/snippet}
			</ChoiceCard>
		{/each}
	</ChoiceGroup>

	<div>
		<LabelledRow label="Main" help="Choose the font for headings, numbers and other large text.">
			<Select
				label="Main font"
				value={theme.faceDisplay}
				options={MAIN_OPTIONS}
				onValueChange={(next: string) => chooseMain(next as DisplayFace)}
			>
				{#snippet optionLabel(option)}
					<span class="face-name main" data-face-display={option.value}>{option.label}</span>
				{/snippet}
			</Select>
		</LabelledRow>

		<LabelledRow
			id="appearance.theme_face_body"
			label="Secondary"
			help="Choose the font for all other text."
		>
			<Select
				label="Secondary font"
				value={theme.faceBody}
				options={SECOND_OPTIONS}
				onValueChange={(next: string) => chooseSecond(next as BodyFace)}
			>
				{#snippet optionLabel(option)}
					<span class="face-name second" data-face-body={option.value}>{option.label}</span>
				{/snippet}
			</Select>
		</LabelledRow>
	</div>
</section>

<style>
	.block {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-start: var(--space-4);
	}

	.accents :global(.accent[aria-checked='true']) {
		border-color: var(--sift-accent-text);
		background: var(--sift-accent-bg);
	}

	.default {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.sample {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		block-size: 44px;
		margin-block-end: var(--space-2);
		padding: var(--space-2);
		border-radius: var(--radius-sm);
		background: var(--sift-page-fill);
	}

	.sample-card {
		flex: 1;
		block-size: 100%;
		border: 1px solid transparent;
		border-radius: var(--radius-sm);
		background: var(--sift-card);
	}

	.sample-accent {
		flex: none;
		inline-size: 28px;
		block-size: 100%;
		border-radius: var(--radius-sm);
		background: var(--sift-accent);
	}

	.chosen-note {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.sample-accent {
			inline-size: var(--space-3);
		}
	}

	.accents {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.accents :global(.accent) {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		min-block-size: var(--control-height);
		padding-inline: var(--space-3);
		border: 1px solid var(--sift-line-strong);
		background: var(--sift-surface-2);
		font: var(--text-label);
		color: var(--sift-ink);
	}

	.kept :global(.saved-dot-trigger) {
		display: inline-flex;
	}

	.kept-line {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}

	.keep {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: var(--space-2);
		margin-block-start: var(--space-3);
	}

	.keep-said {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.dot {
		flex: none;
		inline-size: var(--colour-marker);
		block-size: var(--colour-marker);
		border-radius: var(--radius-full);
		background: var(--sift-accent);
	}

	.dot.rainbow {
		background: var(--accent-rainbow);
	}

	.accent-name {
		color: var(--sift-ink);
	}

	.face-name {
		white-space: nowrap;
	}

	.face-name.main {
		font-family: var(--font-display);
	}

	.face-name.second {
		font-family: var(--font-sans);
	}

	.face-sample {
		display: flex;
		align-items: baseline;
		gap: var(--space-3);
		margin-block-end: var(--space-2);
	}

	.face-display {
		font: var(--text-display);
		letter-spacing: var(--tracking-display);
		color: var(--sift-ink);
	}

	.face-data {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink-2);
	}
</style>
