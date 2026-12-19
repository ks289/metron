import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { Title } from "./Title";

test("renders the page heading", () => {
	expect(renderToStaticMarkup(<Title />)).toBe("<h1>Metron</h1>");
});
