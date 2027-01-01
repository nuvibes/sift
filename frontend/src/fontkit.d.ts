declare module 'fontkit' {
	export interface Glyph {
		advanceWidth: number;
	}
	export interface Font {
		availableFeatures?: string[];
		glyphForCodePoint(codePoint: number): Glyph;
	}
	export function create(buffer: Buffer | Uint8Array): Font;
}
