const weightInputs = Array.from(document.querySelectorAll("[data-recommendation-weight] input"));
const numberFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

function validateWeights() {
    const hasPositiveWeight = weightInputs.some((input) => input.valueAsNumber > 0);
    weightInputs[0].setCustomValidity(hasPositiveWeight ? "" : "Укажите ненулевой вес хотя бы для одного критерия.");
}

for (const range of document.querySelectorAll(".recommendation-range")) {
    const input = range.querySelector("input");
    const output = range.querySelector("output");
    const updateValue = () => {
        output.value = numberFormat.format(input.valueAsNumber);
    };
    input.addEventListener("input", updateValue);
    updateValue();
}

for (const input of weightInputs) {
    input.addEventListener("input", validateWeights);
}
validateWeights();
