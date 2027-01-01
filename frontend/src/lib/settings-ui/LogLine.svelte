<script lang="ts" module>
	import type { components } from '$lib/api/schema';

	type LogLine = components['schemas']['LogLine'];

	export function record(raw: string): Record<string, unknown> | null {
		try {
			const held: unknown = JSON.parse(raw);
			if (!held || typeof held !== 'object' || Array.isArray(held)) return null;
			return held as Record<string, unknown>;
		} catch {
			return null;
		}
	}

	export function fields(raw: string): [string, string][] {
		const one = record(raw);
		if (!one) return [];
		return Object.entries(one)
			.filter(([key]) => key !== 'timestamp' && key !== 'level' && key !== 'event')
			.map(([key, value]) => [key, typeof value === 'string' ? value : JSON.stringify(value)]);
	}

	export function rest(raw: string): string {
		if (!record(raw)) return raw;
		return fields(raw)
			.map(([key, value]) => `${key}=${value}`)
			.join('  ');
	}

	export type { LogLine };
</script>

<script lang="ts">
	interface Props {
		line: LogLine;
		at: string;
		from?: string;
	}

	let { line, at, from }: Props = $props();

	const said = $derived(line.event ? fields(line.raw) : []);
</script>

<p
	class="line"
	class:marked={from !== undefined}
	class:bad={line.level === 'error' || line.level === 'critical'}
	class:warn={line.level === 'warning'}
>
	<span class="when">{at}</span>
	<span class="level">{line.level ?? ''}</span>
	{#if from !== undefined}<span class="from">{from}</span>{/if}
	<span class="said">
		<span class="what" class:raw={!line.event}>
			{line.event ?? line.raw}
		</span>{#each said as [key, value], index (index)}{' '}<span class="key">{key}=</span><span
				class="value"
			>
				{value}
			</span>{/each}
	</span>
</p>

<style>
	.line {
		--log-time: 14ch;
		scroll-snap-align: start;
		display: grid;
		grid-template-columns: var(--log-time) 4.5rem minmax(0, 1fr);
		max-inline-size: none;
		align-items: start;
		gap: var(--space-2);
		margin: 0;
		padding: var(--space-1) var(--space-3);
		font: var(--text-data);
		color: var(--sift-ink-2);
	}

	.line.marked {
		grid-template-columns: var(--log-time) 4.5rem 5.5rem minmax(0, 1fr);
	}

	.when,
	.level,
	.from {
		color: var(--sift-ink-3);
		white-space: nowrap;
	}

	.when {
		font-variant-numeric: tabular-nums;
	}

	.said {
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.what {
		font-weight: 600;
		color: var(--sift-ink);
	}

	.what.raw {
		font-weight: inherit;
	}

	.key {
		color: var(--sift-ink-3);
	}

	.value {
		color: var(--sift-ink-2);
	}

	.warn .level,
	.warn .what {
		color: var(--sift-warn);
	}

	.bad .level,
	.bad .what {
		color: var(--sift-bad-text);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.line {
			grid-template-columns: var(--log-time) minmax(0, 1fr);
			row-gap: 0;
		}

		.line.marked {
			grid-template-columns: var(--log-time) 4.5rem minmax(0, 1fr);
		}

		.said {
			grid-column: 1 / -1;
		}
	}
</style>
