<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'PasswordStrength',
		category: 'control',
		role: 'which rules a typed password meets, one line each',
		basis: 'own',
		states: ['weak', 'strong']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui's Meter would fit the bar and not the component. */
	import Icon from '$lib/components/Icon.svelte';
	import { assess } from '$lib/shell/password-strength';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';

	interface Props {
		password: string;
		id?: string;
	}

	let { password, id }: Props = $props();

	const result = $derived(assess(password));

	const AFTER_TYPING_MS = 350;
	let breached = $state<boolean | null>(null);

	$effect(() => {
		const typed = password;
		breached = null;
		if (typed.length === 0) return;
		let dropped = false;
		const timer = setTimeout(() => {
			void api
				.post<components['schemas']['PasswordCheckResponse']>('/auth/password/check', {
					body: { password: typed }
				})
				.then((answer) => {
					if (!dropped) breached = answer.breached;
				})
				.catch(() => {});
		}, AFTER_TYPING_MS);
		return () => {
			dropped = true;
			clearTimeout(timer);
		};
	});

	const LEAK_RULE = "A password that isn't on a list of leaked passwords";

	const WORDS: Record<string, string> = {
		weak: 'Weak',
		fair: 'Fair',
		good: 'Good',
		strong: 'Strong'
	};
</script>

{#if result.strength !== 'empty'}
	<div class="strength" {id} aria-live="polite">
		<div class="meter" data-strength={result.strength}>
			{#each [1, 2, 3, 4] as step (step)}
				<span class="step" class:lit={step <= result.score}></span>
			{/each}
			<span class="word">{WORDS[result.strength]}</span>
		</div>

		<ul class="rules">
			{#each result.rules as rule (rule.label)}
				<li class:met={rule.met}>
					<Icon name={rule.met ? 'check' : 'close'} size={16} />
					{rule.label}
				</li>
			{/each}
			<li class:met={breached === false} class:failed={breached === true}>
				<Icon
					name={breached === false ? 'check' : breached === true ? 'close' : 'schedule'}
					size={16}
				/>
				{breached === true ? 'This password is on a list of leaked passwords' : LEAK_RULE}
			</li>
		</ul>
	</div>
{/if}

<style>
	.strength {
		margin-block-start: var(--space-2);
	}

	.meter {
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.step {
		block-size: var(--space-1);
		flex: 1 1 0;
		border-radius: var(--radius-full);
		background: var(--sift-surface-3);
		transition: background-color var(--dur-instant) var(--ease);
	}

	.word {
		flex: none;
		min-inline-size: 3.5em;
		text-align: end;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.meter[data-strength='weak'] .step.lit {
		background: var(--sift-bad);
	}

	.meter[data-strength='fair'] .step.lit {
		background: var(--sift-warn);
	}

	.meter[data-strength='good'] .step.lit,
	.meter[data-strength='strong'] .step.lit {
		background: var(--sift-ok);
	}

	.meter[data-strength='weak'] .word {
		color: var(--sift-bad-text);
	}

	.meter[data-strength='strong'] .word {
		color: var(--sift-ok);
	}

	.rules {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: var(--space-2) 0 0;
		padding: 0;
		list-style: none;
	}

	li {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	li.met {
		color: var(--sift-ok);
	}

	li.failed {
		color: var(--sift-bad-text);
	}
</style>
