<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'SplitButton',
		category: 'primitive',
		role: 'a main act and a second one sharing its edge, or a door to a few',
		basis: 'composes:Button,MenuButton',
		states: ['with an act', 'with a menu', 'a door on each half']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no split button in it. */
	import type { Snippet } from 'svelte';
	import type { HTMLButtonAttributes } from 'svelte/elements';

	import Button, { type ButtonTone } from '$lib/components/common/Button.svelte';
	import { glyphsAlone } from '$lib/components/common/bar-room';
	import Hint from '$lib/components/common/Hint.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props extends Omit<HTMLButtonAttributes, 'class'> {
		tone?: ButtonTone;
		icon?: IconName;
		children?: Snippet;
		leadMenu?: Snippet;
		leadMenuScrolls?: boolean;
		leadMenuLabel?: string;
		leadLabel?: string;
		trailingIcon?: IconName;
		trailingLabel: string;
		ontrailing?: () => void;
		why?: { heading: string; sentence: string };
		leadDisabled?: boolean;
		menu?: Snippet;
		ontrailingenter?: () => void;
		ontrailingleave?: () => void;
		trailingDisabled?: boolean;
		full?: boolean;
		busy?: boolean;
	}

	let {
		tone = 'secondary',
		icon,
		children,
		leadMenu,
		leadMenuLabel,
		leadLabel = leadMenuLabel,
		leadMenuScrolls = true,
		trailingIcon = 'expand_more',
		trailingLabel,
		ontrailing,
		menu,
		ontrailingenter,
		ontrailingleave,
		trailingDisabled = false,
		full = false,
		leadDisabled = false,
		why,
		busy = false,
		...rest
	}: Props = $props();

	const alone = glyphsAlone();
	const named = $derived(alone?.() === true && leadLabel !== undefined);

	$effect(() => {
		if (leadMenu !== undefined && !leadMenuLabel) {
			throw new Error('A main half that opens a menu has to name it. See `leadMenuLabel`.');
		}
	});
</script>

<div class="split" class:full role="group">
	{#snippet lead()}
		{#if leadMenu}
			<MenuButton
				label={leadMenuLabel ?? ''}
				disabled={leadDisabled || busy || rest.disabled === true}
				scrolls={leadMenuScrolls}
			>
				{#snippet trigger({ props })}
					<Button {...props} {tone} {icon} {full} {busy} type="button">
						{#if children}{@render children()}{/if}
					</Button>
				{/snippet}
				{@render leadMenu()}
			</MenuButton>
		{:else}
			<Button
				{tone}
				{icon}
				{full}
				{busy}
				{...rest}
				disabled={leadDisabled || rest.disabled === true}
			>
				{#if children}{@render children()}{/if}
			</Button>
		{/if}
	{/snippet}
	<span class="half lead">
		{#if why || alone}
			<Hint
				onlyWhy={!named}
				heading={why?.heading ?? leadLabel ?? ''}
				sentence={why?.sentence ?? ''}
				stretch={full}
				shrinks
			>
				{@render lead()}
			</Hint>
		{:else}
			{@render lead()}
		{/if}
	</span>
	<span class="half trail">
		{#if menu}
			<MenuButton
				label={trailingLabel}
				disabled={trailingDisabled || busy || rest.disabled === true}
			>
				{#snippet trigger({ props })}
					<Tooltip label={trailingLabel} placement="bottom">
						<Button
							{...props}
							{tone}
							icon={trailingIcon}
							type="button"
							aria-label={trailingLabel}
							onmouseenter={ontrailingenter}
							onmouseleave={ontrailingleave}
						/>
					</Tooltip>
				{/snippet}
				{@render menu()}
			</MenuButton>
		{:else}
			<Tooltip label={trailingLabel} placement="bottom">
				<Button
					{tone}
					icon={trailingIcon}
					type="button"
					disabled={trailingDisabled || busy || rest.disabled}
					aria-label={trailingLabel}
					onclick={ontrailing}
					onmouseenter={ontrailingenter}
					onmouseleave={ontrailingleave}
				/>
			</Tooltip>
		{/if}
	</span>
</div>

<style>
	.split {
		display: inline-flex;
		align-items: stretch;
		max-inline-size: 100%;
	}

	.half {
		display: inline-flex;
	}

	.split.full {
		display: flex;
		inline-size: 100%;
	}

	.split.full .lead {
		flex: 1 1 auto;
	}

	.lead {
		flex: 0 1 auto;
		min-inline-size: 0;
	}

	.lead :global(.btn) {
		min-inline-size: 0;
		white-space: normal;
	}

	.trail {
		flex: 0 0 auto;
	}

	.lead :global(.btn) {
		border-start-end-radius: 0;
		border-end-end-radius: 0;
	}

	.trail :global(.btn) {
		border-start-start-radius: 0;
		border-end-start-radius: 0;
		border-inline-start: 1px solid color-mix(in oklab, currentColor 28%, transparent);
	}

	.split :global(.btn:focus-visible) {
		position: relative;
		z-index: 1;
	}
</style>
