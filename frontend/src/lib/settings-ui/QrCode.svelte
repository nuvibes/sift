<script lang="ts">
	/* A QR code, made in the page by `qrPicture`: nothing it carries is sent anywhere to be drawn. */
	import { qrPicture } from '$lib/shell/qr';

	interface Props {
		/** What the code carries. */
		text: string;
		/** What a screen reader says in its place. */
		label: string;
	}

	let { text, label }: Props = $props();
</script>

<img class="qr" src={qrPicture(text)} alt={label} />

<style>
	/* Square, and pixel-sharp when scaled, so a camera finds every module. */
	.qr {
		display: block;
		inline-size: var(--qr-square);
		block-size: var(--qr-square);
		image-rendering: pixelated;
		border-radius: var(--radius-sm);
	}
</style>
