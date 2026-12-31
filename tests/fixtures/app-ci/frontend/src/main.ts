import { dollars } from "./money";
import { total } from "./shelf";

const shown = document.querySelector("#total");
if (shown) shown.textContent = dollars(total([{ name: "mug", cents: 1250, count: 2 }]));
