import pyomo.environ as pyo
solver = 'appsi_highs'

SOLVER = pyo.SolverFactory(solver)
assert SOLVER.available(), f'Solver {solver} is not available.'


# create model
model = pyo.ConcreteModel('Production planning V1')

#create decision variables
model.x_M = pyo.Var(bounds=(0, None)) # amount of raw material used
model.x_A = pyo.Var(bounds=(0, 80)) # amount of Labour A used
model.x_B = pyo.Var(bounds=(0, 100)) # amount of Labour B used

model.y_U = pyo.Var(bounds=(0, 40)) # number of U units to produce
model.y_V = pyo.Var(bounds=(0, None)) # number of V units to produce

# display updated model
model.display()

# create expressions
model.revenue = 270 * model.y_U + 210 * model.y_V
model.cost = 10 * model.x_M + 50 * model.x_A + 40 * model.x_B

# expressions can be printed
print(model.revenue)
print(model.cost)

# objective
@model.Objective(sense=pyo.maximize)
def profit(m):
    return m.revenue - m.cost

# constraints
@model.Constraint()
def raw_materials(m):
    return 10 * m.y_U + 9 * m.y_V <= m.x_M


@model.Constraint()
def labor_A(m):
    return 1 * m.y_U + 1 * m.y_V <= m.x_A


@model.Constraint()
def labor_B(m):
    return 2 * m.y_U + 1 * m.y_V <= m.x_B

# solve the model
results = SOLVER.solve(model, tee=True)
#model.pprint()
#model.profit.pprint()
pyo.value(model.profit)

print(f" Profit = {pyo.value(model.profit): 9.2f}")
print(f"Revenue = {pyo.value(model.revenue): 9.2f}")
print(f"   Cost = {pyo.value(model.cost): 9.2f}")
print("x_A =", model.x_A())
print("x_B =", model.x_B())
print("x_M =", model.x_M())

# creating reports with pandas
import pandas as pd

# create pandas series for production and raw materials
production = pd.Series(
    {
        "U": pyo.value(model.y_U),
        "V": pyo.value(model.y_V),
    }
)

raw_materials = pd.Series(
    {
        "A": pyo.value(model.x_A),
        "B": pyo.value(model.x_B),
        "M": pyo.value(model.x_M),
    }
)

# display pandas series
print(production)
print(raw_materials)