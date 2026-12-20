"""Pure operations on saved recipes: answering clarifications and scaling."""
from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel

from .models import Certainty, ClarificationAnswer, Recipe, now
from .quantities import ScaledQuantity, parse_quantity, scale_quantity


class ClarificationNotFound(KeyError):
    pass


def answer_clarification(recipe: Recipe, ans: ClarificationAnswer) -> Recipe:
    """Apply a user answer. The original spoken value is retained on the
    clarification (previous_value) and in the ingredient's evidence."""
    r = recipe.model_copy(deep=True)
    clr = next((c for c in r.clarifications if c.clarification_id == ans.clarification_id), None)
    if clr is None:
        raise ClarificationNotFound(ans.clarification_id)
    clr.user_answer = ans.answer
    clr.confirmed_at = now()

    if clr.field_path.startswith("ingredients[") and clr.field_path.endswith("].quantity"):
        ing_id = clr.field_path[len("ingredients["):-len("].quantity")]
        for ing in r.ingredients:
            if ing.ingredient_id == ing_id:
                ing.quantity = parse_quantity(ans.answer)
                ing.certainty = Certainty.USER_CONFIRMED
                ing.requires_confirmation = False
                clr.updated_value = ans.answer
    elif clr.field_path.startswith("steps["):
        step_id = clr.field_path[len("steps["):].split("]")[0]
        for st in r.steps:
            if st.step_id == step_id:
                if clr.field_path.endswith(".duration_text"):
                    st.duration_text = ans.answer
                st.certainty = Certainty.USER_CONFIRMED
                st.requires_confirmation = False
                clr.updated_value = ans.answer
    r.updated_at = now()
    return r


class ScaledIngredient(BaseModel):
    ingredient_id: str
    name: str
    result: ScaledQuantity


class ScaleResponse(BaseModel):
    recipe_id: str
    base_servings: int
    target_servings: int
    factor: Decimal
    ingredients: list[ScaledIngredient]


class ServingsUnknown(ValueError):
    pass


def scale_recipe(recipe: Recipe, target_servings: int) -> ScaleResponse:
    if not recipe.servings:
        raise ServingsUnknown("Set the base servings before scaling")
    factor = Decimal(target_servings) / Decimal(recipe.servings)
    return ScaleResponse(
        recipe_id=recipe.recipe_id,
        base_servings=recipe.servings,
        target_servings=target_servings,
        factor=factor.quantize(Decimal("0.0001")),
        ingredients=[
            ScaledIngredient(ingredient_id=i.ingredient_id, name=i.name_normalized,
                             result=scale_quantity(i.quantity, factor))
            for i in recipe.ingredients
        ],
    )
