"""Thin PathSim publication of an explicitly selected algebraic group."""

from pathsim.blocks import Function


class AlgebraicGroupBlock(Function):
    """One memoryless numerical block, with independent logical components.

    Input mapping belongs to the assembly. PathSim still resolves outer loops
    and integrates native states; this adapter only evaluates a callback.
    """

    def __init__(self, group, map_inputs, initial):
        self.group = group
        super().__init__(lambda *u: group.solve(map_inputs(*u), initial))

    def reset(self):
        super().reset()
        self.group.reset()
