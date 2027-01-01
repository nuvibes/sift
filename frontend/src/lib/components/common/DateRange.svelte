<script lang="ts" module>
	import type { Snippet } from 'svelte';
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'DateRange',
		category: 'control',
		role: 'a span between two dates, picked from one calendar',
		basis: 'bits-ui:DateRangePicker',
		states: ['empty', 'filled', 'disabled']
	} satisfies DesignEntry;

	export interface DaySpan {
		from?: string;
		to?: string;
	}
</script>

<script lang="ts">
	import { DateRangePicker, Portal } from 'bits-ui';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import { CalendarDate, type DateValue } from '@internationalized/date';

	import Icon from '$lib/components/Icon.svelte';
	import { stage } from '$lib/components/shell/stage.svelte';
	import PageShield from './PageShield.svelte';

	interface Props {
		beside?: Snippet;
		value?: DaySpan;
		onchange?: (value: DaySpan) => void;
		label?: string;
		disabled?: boolean;
	}

	let {
		value = {},
		onchange,
		label = 'A range of days',
		beside,
		disabled = false
	}: Props = $props();

	let open = $state(false);
	closesOnBack({ open: () => open, close: () => (open = false) });

	function openFromField(event: MouseEvent) {
		if (disabled || (event.target as HTMLElement | null)?.closest('.open')) return;
		open = true;
	}

	function toValue(day: string | undefined): DateValue | undefined {
		const parts = day?.match(/^(\d{4})-(\d{2})-(\d{2})$/);
		if (!parts) return undefined;
		return new CalendarDate(Number(parts[1]), Number(parts[2]), Number(parts[3]));
	}

	function toText(day: DateValue | undefined): string | undefined {
		if (!day) return undefined;
		return `${String(day.year).padStart(4, '0')}-${String(day.month).padStart(2, '0')}-${String(day.day).padStart(2, '0')}`;
	}

	const picked = $derived({ start: toValue(value.from), end: toValue(value.to) });
</script>

<DateRangePicker.Root
	weekdayFormat="short"
	bind:open
	{disabled}
	value={picked}
	onValueChange={(next) =>
		onchange?.({ from: toText(next?.start ?? undefined), to: toText(next?.end ?? undefined) })}
>
	<DateRangePicker.Label class="date-label">{label}</DateRangePicker.Label>

	<!-- svelte-ignore a11y_click_events_have_key_events -->
	<!-- svelte-ignore a11y_no_static_element_interactions -->
	<div class="line">
		<div class="date-field" data-unfinished={open ? '' : undefined} onclick={openFromField}>
			{#each ['start', 'end'] as const as part (part)}
				<DateRangePicker.Input type={part}>
					{#snippet children({ segments })}
						{#each segments as { part: segment, value: text }, at (at)}
							<DateRangePicker.Segment part={segment} class="segment">
								{text}
							</DateRangePicker.Segment>
						{/each}
					{/snippet}
				</DateRangePicker.Input>
				{#if part === 'start'}<span class="to" aria-hidden="true">to</span>{/if}
			{/each}

			<DateRangePicker.Trigger {disabled} aria-label="Open the calendar">
				{#snippet child({ props })}
					<button {...props} class="open" type="button">
						<Icon name="calendar_month" size={16} />
					</button>
				{/snippet}
			</DateRangePicker.Trigger>
		</div>
		{@render beside?.()}
	</div>

	<Portal to={stage.whatFillsTheWindow ?? undefined}>
		<PageShield up={open} />
		<DateRangePicker.Content sideOffset={6} class="date-content">
			<DateRangePicker.Calendar>
				{#snippet children({ months, weekdays })}
					<div class="head">
						<DateRangePicker.PrevButton>
							{#snippet child({ props })}
								<button {...props} aria-label="Previous month" class="step" type="button">
									<Icon name="chevron_left" size={16} />
								</button>
							{/snippet}
						</DateRangePicker.PrevButton>
						<DateRangePicker.Heading class="month" />
						<DateRangePicker.NextButton>
							{#snippet child({ props })}
								<button {...props} aria-label="Next month" class="step" type="button">
									<Icon name="chevron_right" size={16} />
								</button>
							{/snippet}
						</DateRangePicker.NextButton>
					</div>

					{#each months as month (month.value)}
						<DateRangePicker.Grid class="grid">
							<DateRangePicker.GridHead>
								<DateRangePicker.GridRow>
									{#each weekdays as day (day)}
										<DateRangePicker.HeadCell class="weekday">
											{day.slice(0, 2)}
										</DateRangePicker.HeadCell>
									{/each}
								</DateRangePicker.GridRow>
							</DateRangePicker.GridHead>
							<DateRangePicker.GridBody>
								{#each month.weeks as week (week[0])}
									<DateRangePicker.GridRow>
										{#each week as date (date)}
											<DateRangePicker.Cell {date} month={month.value} class="cell">
												<DateRangePicker.Day class="day" />
											</DateRangePicker.Cell>
										{/each}
									</DateRangePicker.GridRow>
								{/each}
							</DateRangePicker.GridBody>
						</DateRangePicker.Grid>
					{/each}
				{/snippet}
			</DateRangePicker.Calendar>
		</DateRangePicker.Content>
	</Portal>
</DateRangePicker.Root>

<style>
	.line {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	:global(.date-label) {
		display: block;
		margin-block-end: var(--space-1);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.to {
		margin-inline: var(--space-1);
		color: var(--sift-ink-3);
	}

	.open,
	.step {
		display: inline-grid;
		place-items: center;
		inline-size: calc(var(--control-height) - var(--space-1));
		block-size: calc(var(--control-height) - var(--space-1));
		padding: 0;
		border: 0;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--sift-ink-2);
		cursor: pointer;
	}

	.open,
	.step {
		transition:
			background var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	.open:hover,
	.step:hover {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
		color: var(--hover-ink);
	}

	.open:focus-visible,
	.step:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	:global(.date-content) {
		z-index: var(--z-menu);
		padding: var(--space-3);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-md);
		background: var(--sift-surface-3);
		box-shadow: var(--elev-2);
	}

	.head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
		margin-block-end: var(--space-2);
	}

	:global(.date-content .month) {
		font: var(--text-label);
		color: var(--sift-ink);
	}

	:global(.date-content .grid) {
		border-collapse: collapse;
	}

	:global(.date-content .weekday) {
		padding-block-end: var(--space-1);
		color: var(--sift-ink-3);
		font: var(--text-micro);
		font-weight: 400;
	}

	:global(.date-content .cell) {
		padding: 0;
	}

	:global(.date-content .day) {
		display: grid;
		place-items: center;
		inline-size: var(--space-8);
		block-size: var(--space-8);
		border-radius: var(--radius-sm);
		color: var(--sift-ink);
		font: var(--text-body-sm);
		cursor: pointer;
	}

	:global(.date-content .day) {
		transition: background var(--dur-instant) var(--ease);
	}

	:global(.date-content .day:hover) {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	:global(.date-content .day[data-outside-month]) {
		color: var(--sift-ink-3);
	}

	:global(.date-content .day[data-disabled]) {
		color: var(--sift-ink-4);
		cursor: default;
	}

	:global(.date-content .day[data-selected]) {
		background: var(--sift-accent-bg);
	}

	:global(.date-content .day[data-selection-start]),
	:global(.date-content .day[data-selection-end]) {
		background: var(--sift-accent);
		color: var(--primary-foreground);
	}

	:global(.date-content .day[data-today]:not([data-selected])) {
		box-shadow: inset 0 0 0 var(--hairline) var(--sift-line-strong);
	}

	:global(.date-content .day:focus-visible) {
		outline: none;
		box-shadow: var(--focus-ring);
	}
</style>
