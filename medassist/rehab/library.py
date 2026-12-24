"""Built-in musculoskeletal exercises: what each is for, how to do it, and its picture.

The local model may suggest any exercise (owner's choice), but these have reviewed
instructions and an illustration, so plans use them where they fit; anything else gets the
physiotherapist's own photo, or no picture. Wording is for the patient: plain words, second
person, one action per step. "purpose" is the general reason; a plan adds a line tying it to
the patient's own problem.

Poses are side views facing right unless noted; lying poses have the head on the left.
"""

import functools
from dataclasses import dataclass, field

from medassist.rehab.figures import GROUND, HIP_HALF, SEAT, STAND_HIP, THIGH, Figure, Pose, render_png

# --- Positions ----------------------------------------------------------------
LYING_HIP = (0.0, 0.065)
CROOK_FOOT = (0.31, GROUND)        # feet flat, knees bent, lying on the back
SIT_HIP = (0.0, SEAT + 0.035)
SIT_FOOT = (THIGH + 0.03, GROUND)
SIT_HANDS = (0.17, SEAT + 0.075)   # resting on the thighs
CHAIR_AHEAD = 0.42                 # a chair in front to hold, its back towards the person
CHAIR_BACK_TOP = (CHAIR_AHEAD - 0.17, SEAT + 0.30)


def lying(**kw):
    """On the back, legs straight, arms by the sides."""
    return Pose(**{"hip": LYING_HIP, "trunk": 180, "arm_r": (-3, -3), "leg_r": (0, 0, 90), **kw})


def crook(**kw):
    """On the back with both knees bent and feet flat."""
    return lying(**{"foot_r_at": CROOK_FOOT, "leg_r": (0, 0, 0), **kw})


def prone(**kw):
    """Face down, forehead resting, legs straight."""
    return Pose(**{"hip": LYING_HIP, "trunk": 180, "head": 180, "face": -90, "arm_r": (-3, -3),
                   "leg_r": (0, 0, -70), **kw})


def all_fours(**kw):
    """Hands under the shoulders, knees under the hips, facing left."""
    return Pose(**{"hip": (0.0, THIGH + 0.02), "trunk": 169, "head": 175, "face": -95, "arm_r": (-90, -90),
                   "leg_r": (-90, 0, 0), **kw})


def sitting(**kw):
    """On a chair, feet flat, hands on the thighs."""
    return Pose(**{"hip": SIT_HIP, "trunk": 92, "foot_r_at": SIT_FOOT, "leg_r": (0, 0, 0),
                   "hand_r_at": SIT_HANDS, **kw})


def standing(**kw):
    return Pose(**kw)


def holding_chair(**kw):
    """Standing behind a chair, both hands on its back."""
    return Pose(**{"hand_r_at": CHAIR_BACK_TOP, "flip_arm_r": True, **kw})


def side_lying(**kw):
    """On the side, seen from the front: head on the left, resting on the lower arm; top leg above.
    The trunk tilts slightly because the shoulders are wider than the hips."""
    return Pose(**{"view": "front", "hip": (0.0, HIP_HALF + GROUND), "trunk": 174.5, "head": 180,
                   "arm_l": (180, 180), "arm_r": (-8, -8), "leg_r": (0, 0, 0), "leg_l": (0, 0, 0), **kw})


SIT_PROPS = (("chair", -0.03),)
CHAIR_PROPS = (("chair", CHAIR_AHEAD),)


@dataclass(frozen=True)
class Exercise:
    id: str
    name: str
    region: str
    purpose: str                 # what it's for, in plain words
    steps: tuple                 # how to do it, one action per step
    cautions: tuple              # take care / stop if
    sets: int
    reps: int                    # 0 for a held position
    hold_seconds: int
    frequency: str
    figure: Figure
    equipment: tuple = ()
    aliases: tuple = field(default=())   # other names a clinician or the model might use


EXERCISES = [
    # --- Knee ------------------------------------------------------------------
    Exercise(
        "quad_set", "Static quads (thigh tightening)", "Knee",
        "Wakes up and strengthens the front thigh muscle (quadriceps), which straightens and steadies the "
        "knee, without bending the knee.",
        ("Lie or sit with your leg straight and a rolled towel under your knee.",
         "Pull your toes towards you and tighten the muscle on the front of your thigh.",
         "Press the back of your knee down into the towel.",
         "Hold, then relax completely."),
        ("You should feel the thigh working, not pain in the knee.",),
        3, 10, 5, "3 times a day",
        Figure(lying(leg_r=(4, -6, 90)), lying(leg_r=(0, 0, 100)),
               moves=(("knee_r", 0.0, 0.075),), props=(("roll", 0.245, 0.035, 0.03),)),
        equipment=("towel",), aliases=("quadriceps setting", "quads set", "isometric quads", "static quadriceps")),
    Exercise(
        "straight_leg_raise", "Straight leg raise", "Knee",
        "Strengthens the front thigh and hip muscles that lift and control the leg, keeping the knee straight "
        "and supported.",
        ("Lie on your back. Bend the other knee with that foot flat.",
         "Tighten the front of the thigh of your straight leg and pull the toes up.",
         "Keeping the knee straight, lift the leg to the height of your bent knee.",
         "Lower it slowly."),
        ("Keep your lower back relaxed on the floor.", "Stop if you feel pain in your back."),
        3, 10, 0, "Once a day",
        Figure(lying(leg_r=(0, 0, 95), foot_l_at=CROOK_FOOT, leg_l=(0, 0, 0)),
               lying(leg_r=(33, 33, 125), foot_l_at=CROOK_FOOT, leg_l=(0, 0, 0)), moves=("ankle_r",)),
        aliases=("SLR", "straight-leg raise")),
    Exercise(
        "heel_slide", "Heel slides", "Knee",
        "Gently gets the knee bending further and keeps it moving smoothly.",
        ("Lie on your back with your legs straight.",
         "Slide your heel towards your bottom, bending the knee as far as is comfortable.",
         "Hold for a moment, then slide the heel back until the leg is straight."),
        ("Move within a comfortable stretch; a mild pull is fine, sharp pain is not.",),
        2, 10, 2, "2 times a day",
        Figure(lying(leg_l=(0, 0, 90)),
               lying(foot_r_at=(0.22, GROUND), leg_r=(0, 0, 0), leg_l=(0, 0, 90)), moves=("ankle_r",)),
        aliases=("heel slide", "knee flexion slides")),
    Exercise(
        "short_arc_quad", "Inner-range quads (short arc)", "Knee",
        "Strengthens the front thigh muscle in the last part of straightening the knee, which is needed for "
        "walking and standing steadily.",
        ("Lie on your back with a rolled towel or cushion under your knee.",
         "Keep the back of the knee on the roll and lift your foot until the knee is straight.",
         "Hold, then lower slowly."),
        ("Keep the thigh resting on the roll throughout.",),
        3, 10, 3, "Once a day",
        Figure(lying(leg_r=(14, -16, 75)), lying(leg_r=(14, 14, 104)), moves=("ankle_r",),
               props=(("roll", 0.235, 0.06, 0.055),)),
        equipment=("towel",), aliases=("short arc quads", "SAQ", "inner range quadriceps")),
    Exercise(
        "seated_knee_extension", "Seated knee straightening", "Knee",
        "Strengthens the front thigh muscle through the whole range of straightening the knee.",
        ("Sit tall on a chair with your feet flat.",
         "Straighten one knee until the leg is level, pulling your toes up.",
         "Hold, then lower the foot slowly."),
        ("Don't swing the leg; move slowly in both directions.",),
        3, 10, 3, "Once a day",
        Figure(sitting(foot_l_at=SIT_FOOT, leg_l=(0, 0, 0)),
               sitting(foot_r_at=None, leg_r=(0, 0, 90), foot_l_at=SIT_FOOT, leg_l=(0, 0, 0)),
               moves=("ankle_r",), props=SIT_PROPS),
        equipment=("chair",), aliases=("long arc quads", "LAQ", "seated knee extension", "knee extension")),
    Exercise(
        "sit_to_stand", "Sit to stand", "Knee",
        "Builds strength in the thighs and hips for getting up from a chair, climbing stairs and walking.",
        ("Sit near the front of a firm chair with your feet slightly behind your knees.",
         "Lean forward and stand up, pushing through your heels. Use your hands only if you need to.",
         "Stand up tall, then sit back down slowly with control."),
        ("Use a chair that won't slide, with arms if you need them.", "Stop if you feel dizzy."),
        3, 8, 0, "Once a day",
        Figure(sitting(hip=(0.0, SEAT + 0.035), trunk=98, foot_r_at=(0.21, GROUND), hand_r_at=(0.15, SEAT + 0.08)),
               standing(hip=(0.12, STAND_HIP[1])), moves=("pelvis",), props=(("chair", -0.03),)),
        equipment=("chair",), aliases=("sit-to-stand", "chair stands", "chair rise", "STS")),
    Exercise(
        "wall_squat", "Wall slide (supported squat)", "Knee",
        "Strengthens the thighs and buttocks with the wall supporting your back, so the knees are loaded "
        "gently.",
        ("Stand with your back against a wall and your feet about a foot in front of it, hip-width apart.",
         "Slide your back down the wall, bending your knees, only as far as is comfortable.",
         "Keep your knees in line with your toes. Hold, then slide back up."),
        ("Don't go lower than a quarter to half squat unless your physiotherapist says so.",
         "Stop if your knee hurts more than a mild ache."),
        3, 10, 5, "Once a day",
        Figure(standing(hip=(-0.07, 0.47), foot_r_at=(0.12, GROUND), leg_r=(0, 0, 0)),
               standing(hip=(-0.07, 0.36), foot_r_at=(0.12, GROUND), leg_r=(0, 0, 0)),
               moves=("pelvis",), props=(("wall", -0.115),)),
        equipment=("wall",), aliases=("wall squat", "wall sit", "wall slides")),
    Exercise(
        "mini_squat", "Mini squats", "Knee",
        "Strengthens the thighs and buttocks in standing, building control for everyday bending.",
        ("Stand holding the back of a chair, feet hip-width apart.",
         "Bend your knees and push your hips back as if to sit, keeping your knees over your toes.",
         "Go a quarter of the way down, then stand back up tall."),
        ("Keep your weight through your heels.", "Stop if your knee hurts more than a mild ache."),
        3, 10, 0, "Once a day",
        Figure(holding_chair(), holding_chair(hip=(-0.09, 0.37), trunk=78, foot_r_at=(0.0, GROUND), leg_r=(0, 0, 0)),
               moves=("pelvis",), props=CHAIR_PROPS),
        equipment=("chair",), aliases=("mini squat", "partial squat", "quarter squat", "squats", "squat")),
    Exercise(
        "step_up", "Step-ups", "Knee",
        "Strengthens the thigh and hip muscles you use on stairs and kerbs.",
        ("Stand facing a low step or the bottom stair, holding a rail if there is one.",
         "Step up with one foot and push through that heel to straighten the leg.",
         "Bring the other foot up, then step down one foot at a time."),
        ("Start with a low step.", "Keep your knee in line with your toes; don't let it fall inwards."),
        3, 10, 0, "Once a day",
        Figure(standing(hip=(-0.12, STAND_HIP[1]), foot_r_at=(0.12, 0.10 + GROUND), leg_r=(0, 0, 0),
                        leg_l=(-90, -90, 0)),
               standing(hip=(0.13, STAND_HIP[1] + 0.10)), moves=("pelvis",), props=(("step", 0.06, 0.30, 0.10),)),
        equipment=("step",), aliases=("step up", "stair step-ups", "forward step-ups")),
    Exercise(
        "standing_hamstring_curl", "Standing knee bends (hamstring curl)", "Knee",
        "Strengthens the muscles on the back of the thigh (hamstrings), which bend the knee and help "
        "protect it.",
        ("Stand holding the back of a chair.",
         "Bend one knee, bringing your heel up towards your bottom.",
         "Keep your thighs side by side. Lower the foot slowly."),
        ("Stand tall; don't lean forward.",),
        3, 10, 0, "Once a day",
        Figure(holding_chair(), holding_chair(leg_r=(-95, 175, -95)), moves=("ankle_r",), props=CHAIR_PROPS),
        equipment=("chair",), aliases=("hamstring curl", "standing knee flexion", "hamstring curls")),
    Exercise(
        "quadriceps_stretch", "Standing thigh stretch (quadriceps)", "Knee",
        "Stretches the muscle on the front of the thigh, which can get tight and pull on the kneecap.",
        ("Stand holding the back of a chair with one hand.",
         "Bend one knee and hold that ankle with your other hand, bringing the heel towards your bottom.",
         "Keep your knees together and stand tall until you feel a stretch in the front of the thigh. Hold."),
        ("If you can't reach your ankle, loop a towel around it.", "Stop if your knee hurts."),
        3, 0, 30, "Once a day",
        Figure(holding_chair(hand_r_at=(-0.05, 0.47), flip_arm_r=False, hand_l_at=CHAIR_BACK_TOP, flip_arm_l=True,
                             leg_r=(-95, 100, 175), leg_l=(-90, -90, 0)), props=CHAIR_PROPS),
        equipment=("chair",), aliases=("quad stretch", "quadriceps stretch", "thigh stretch")),

    # --- Hip -------------------------------------------------------------------
    Exercise(
        "bridge", "Bridging", "Hip",
        "Strengthens the buttock and lower back muscles that support your hips and back when standing, "
        "walking and climbing.",
        ("Lie on your back with your knees bent and feet flat, hip-width apart.",
         "Tighten your buttocks and lift your hips until your body is in a straight line from shoulders to knees.",
         "Hold, then lower slowly."),
        ("Don't arch your back; lift only as high as you can with your buttocks working.",),
        3, 10, 5, "Once a day",
        Figure(crook(), crook(hip=(0.0, 0.19), trunk=205, head=180, arm_r=(-4, -4)), moves=("pelvis",)),
        aliases=("bridge", "glute bridge", "hip bridge", "bridges")),
    Exercise(
        "side_lying_hip_abduction", "Side-lying leg lifts", "Hip",
        "Strengthens the muscles on the side of the hip (gluteus medius), which keep the pelvis level when "
        "you walk and stand on one leg.",
        ("Lie on your side with your head resting on your lower arm and both legs straight.",
         "Lift the top leg towards the ceiling, keeping it in line with your body and toes facing forward.",
         "Hold, then lower slowly."),
        ("Don't let the leg drift forward or roll backwards.",),
        3, 10, 2, "Once a day",
        Figure(side_lying(), side_lying(leg_r=(28, 28, 28)),
               moves=("ankle_r",)),
        aliases=("side lying hip abduction", "side leg raise lying", "hip abduction lying")),
    Exercise(
        "standing_hip_abduction", "Standing side leg lifts", "Hip",
        "Strengthens the side hip muscles that keep you steady when you stand on one leg and walk.",
        ("Stand tall holding a chair or worktop.",
         "Lift one leg out to the side, keeping your toes pointing forward and your body upright.",
         "Lower it slowly."),
        ("Don't lean your body to the other side.",),
        3, 10, 0, "Once a day",
        Figure(standing(view="front", arm_r=(-88, -88), arm_l=(-92, -92), leg_r=(-88, -90, -90), leg_l=(-92, -90, -90)),
               standing(view="front", arm_r=(-88, -88), arm_l=(-92, -92), leg_r=(-60, -60, -60),
                        leg_l=(-92, -90, -90)), moves=("ankle_r",)),
        equipment=("chair",), aliases=("standing hip abduction", "side leg raise", "standing side leg raise")),
    Exercise(
        "standing_hip_extension", "Standing leg backs (hip extension)", "Hip",
        "Strengthens the buttock muscles that push you forward when you walk and climb stairs.",
        ("Stand holding the back of a chair.",
         "Keeping your knee straight, take one leg backwards.",
         "Don't lean forward or arch your back. Bring the leg back slowly."),
        ("It's a small movement; your back should not move.",),
        3, 10, 0, "Once a day",
        Figure(holding_chair(), holding_chair(leg_r=(-112, -112, -22)), moves=("ankle_r",), props=CHAIR_PROPS),
        equipment=("chair",), aliases=("standing hip extension", "hip extension", "leg backs")),
    Exercise(
        "hip_flexor_stretch", "Hip flexor stretch (half kneeling)", "Hip",
        "Stretches the muscles at the front of the hip, which get tight with sitting and can pull on the "
        "lower back.",
        ("Kneel on one knee on a cushion with the other foot flat in front.",
         "Tuck your bottom under and gently shift your weight forward.",
         "Feel a stretch at the front of the hip of the kneeling leg. Hold."),
        ("Keep your back upright; don't arch it.", "Use a cushion under the knee."),
        3, 0, 30, "Once a day",
        Figure(standing(hip=(0.0, 0.25), arm_r=(-60, -60), hand_r_at=(0.22, 0.27), foot_r_at=(0.30, GROUND),
                        leg_r=(0, 0, 0), leg_l=(-112, 180, 180))),
        equipment=("cushion",), aliases=("hip flexor stretch", "kneeling hip flexor stretch", "psoas stretch")),
    Exercise(
        "knee_to_chest", "Knee to chest", "Hip",
        "Gently stretches the buttock and lower back and eases stiffness in the hip.",
        ("Lie on your back with your knees bent and feet flat.",
         "Bring one knee towards your chest and hold it with both hands.",
         "Hold the stretch, then lower the foot back down."),
        ("Keep your head and shoulders relaxed on the floor.",),
        3, 0, 20, "Once a day",
        Figure(crook(), crook(foot_r_at=None, leg_r=(112, -45, -30), hand_r_at=(-0.08, 0.26), flip_arm_r=True,
                              foot_l_at=CROOK_FOOT, leg_l=(0, 0, 0)), moves=("knee_r",)),
        aliases=("knee to chest stretch", "single knee to chest")),
    Exercise(
        "standing_march", "Standing marching", "Hip",
        "Strengthens the muscles at the front of the hip that lift your leg, for walking and stairs.",
        ("Stand tall holding the back of a chair.",
         "Lift one knee up in front of you, as if marching.",
         "Lower it and lift the other."),
        ("Stand tall; don't lean back.",),
        3, 10, 0, "Once a day",
        Figure(holding_chair(), holding_chair(leg_r=(-5, -90, 0)), moves=("knee_r",), props=CHAIR_PROPS),
        equipment=("chair",), aliases=("marching", "hip flexion standing", "standing hip flexion")),
    Exercise(
        "hamstring_stretch", "Seated hamstring stretch", "Hip",
        "Stretches the muscles on the back of the thigh (hamstrings), which can get tight and strain the "
        "lower back and knee.",
        ("Sit near the edge of a chair with one leg straight out, heel on the floor and toes up.",
         "Keep your back straight and lean forward from your hips.",
         "Stop when you feel a stretch down the back of the thigh. Hold."),
        ("Don't bounce.", "Stop if you feel tingling or pain down the leg."),
        3, 0, 30, "Once a day",
        Figure(sitting(trunk=58, foot_r_at=None, leg_r=(-35, -35, 55), hand_r_at=(0.24, 0.135),
                       foot_l_at=SIT_FOOT, leg_l=(0, 0, 0)), props=SIT_PROPS),
        equipment=("chair",), aliases=("hamstring stretch", "hamstrings stretch", "seated hamstring stretch")),
    # --- Lower back ------------------------------------------------------------
    Exercise(
        "pelvic_tilt", "Pelvic tilts", "Lower back",
        "Wakes up the deep tummy muscles that support your lower back and gently moves the lower spine.",
        ("Lie on your back with your knees bent and feet flat.",
         "Tighten your tummy muscles and flatten the small of your back into the floor, tilting your pelvis.",
         "Hold, then relax and let the back return to its natural curve."),
        ("Keep breathing normally.", "It's a small movement; keep your bottom on the floor."),
        2, 10, 5, "2 times a day",
        Figure(crook(spine_curve=-0.04), crook(hip=(0.0, 0.058)), moves=(("pelvis", -0.10, 0.09),)),
        aliases=("pelvic tilt", "posterior pelvic tilt", "pelvic tilting")),
    Exercise(
        "cat_camel", "Cat-camel (back arching)", "Lower back",
        "Gently moves the whole spine through bending and arching, easing stiffness.",
        ("Kneel on all fours with your hands under your shoulders and knees under your hips.",
         "Slowly round your back up towards the ceiling, letting your head drop.",
         "Then slowly let your back sag and lift your head a little.",
         "Move smoothly between the two."),
        ("Move only within a comfortable range.", "Use a cushion under your knees."),
        2, 10, 0, "Once or twice a day",
        Figure(all_fours(spine_curve=0.07, head=168, face=-75), all_fours(spine_curve=-0.10, head=200, face=-120),
               moves=("back",)),
        aliases=("cat camel", "cat cow", "cat-cow", "cat and camel", "spinal flexion extension on all fours")),
    Exercise(
        "bird_dog", "Bird dog", "Lower back",
        "Strengthens the back, buttock and tummy muscles together, training them to keep your back steady "
        "while your arms and legs move.",
        ("Kneel on all fours with your hands under your shoulders and knees under your hips.",
         "Keeping your back flat and still, reach one arm forward and the opposite leg back.",
         "Hold, then return and swap sides."),
        ("Don't let your back sag or twist; reach only as far as you can keep it level.",),
        3, 8, 5, "Once a day",
        Figure(all_fours(), all_fours(arm_r=(172, 172), leg_l=(0, 0, 0), arm_l=(-90, -90)),
               moves=("hand_r", "ankle_l")),
        aliases=("bird-dog", "quadruped arm and leg raise", "opposite arm and leg raise")),
    Exercise(
        "press_up_prone", "Press-ups lying on the front (back extension)", "Lower back",
        "Gently bends the lower back backwards, which often eases back pain that is worse with sitting and "
        "bending forward.",
        ("Lie on your front with your hands on the floor beside your shoulders.",
         "Keeping your hips on the floor, slowly straighten your arms to lift your chest.",
         "Let your lower back relax and sag. Pause, then lower slowly."),
        ("Stop if pain spreads further down your leg; less pain in the leg is a good sign.",
         "Your physiotherapist will tell you how high to go."),
        2, 10, 2, "Every 2–3 hours while it helps",
        Figure(prone(hand_r_at=(-0.17, GROUND)),
               prone(trunk=146, spine_curve=0.06, head=150, face=195, hand_r_at=(-0.19, GROUND)),
               moves=("neck",)),
        aliases=("prone press up", "press up", "McKenzie extension", "extension in lying", "prone extension",
                 "cobra")),
    Exercise(
        "childs_pose", "Child's pose (back stretch)", "Lower back",
        "Gently stretches the lower and middle back and the hips.",
        ("Kneel on the floor and sit back towards your heels.",
         "Lean forward and slide your hands along the floor in front of you.",
         "Rest your forehead down and breathe slowly. Hold."),
        ("Put a cushion between your bottom and heels if your knees are stiff.",),
        3, 0, 30, "Once a day",
        Figure(Pose(hip=(0.0, 0.124), trunk=185, head=200, face=-100, hand_r_at=(-0.60, GROUND + 0.005),
                    leg_r=(-155, 0, 0))),
        aliases=("child's pose", "childs pose", "prayer stretch", "rest position")),
    Exercise(
        "forearm_plank", "Plank on forearms", "Lower back",
        "Strengthens the tummy and back muscles that hold your trunk steady.",
        ("Lie on your front, resting on your forearms with elbows under your shoulders.",
         "Lift your body onto your forearms and toes so it is in a straight line.",
         "Hold, keeping your tummy tight and breathing normally."),
        ("Start on your knees if this is too hard.", "Don't let your hips sag or your back arch."),
        3, 0, 20, "Once a day",
        Figure(Pose(hip=(0.0, 0.13), trunk=169.4, face=-100, arm_r=(-90, 180), leg_r=(-11, -11, -30))),
        aliases=("plank", "front plank", "prone plank")),

    # --- Neck and upper back ---------------------------------------------------
    Exercise(
        "chin_tuck", "Chin tucks", "Neck and upper back",
        "Strengthens the deep neck muscles and corrects a forward head posture that strains the neck.",
        ("Sit or stand tall, looking straight ahead.",
         "Gently slide your chin straight back, as if making a double chin. Don't tip your head down.",
         "Hold, then relax."),
        ("A gentle stretch at the base of the skull is normal.", "Stop if you feel dizzy or pins and needles."),
        2, 10, 5, "Several times a day",
        Figure(sitting(), sitting(head_shift=(-0.035, 0.0)), moves=(("head", 0.0, 0.11),), props=SIT_PROPS),
        equipment=("chair",), aliases=("chin tuck", "neck retraction", "cervical retraction", "chin retraction")),
    Exercise(
        "neck_side_stretch", "Neck side stretch", "Neck and upper back",
        "Stretches the muscles along the side of the neck and top of the shoulder, which tighten with stress "
        "and desk work.",
        ("Sit tall with your shoulders relaxed.",
         "Tilt your head to bring your ear towards your shoulder, keeping your face forward.",
         "Hold the stretch, then repeat on the other side."),
        ("Don't lift your shoulder to meet your ear.", "Stop if you get pins and needles in the arm."),
        3, 0, 20, "2 times a day",
        Figure(standing(view="front", arm_r=(-88, -88), arm_l=(-92, -92), leg_r=(-88, -90, -90), leg_l=(-92, -90, -90)),
               standing(view="front", head=58, arm_r=(-88, -88), arm_l=(-92, -92), leg_r=(-88, -90, -90),
                        leg_l=(-92, -90, -90)), moves=(("head", 0.0, 0.11),)),
        aliases=("upper trapezius stretch", "neck side bend", "lateral neck stretch", "neck stretch")),
    Exercise(
        "shoulder_blade_squeeze", "Shoulder blade squeezes", "Neck and upper back",
        "Strengthens the muscles between the shoulder blades, which hold your shoulders back and help your "
        "posture.",
        ("Sit or stand tall with your arms by your sides and elbows bent.",
         "Squeeze your shoulder blades back and down, as if to hold a pencil between them.",
         "Hold, then relax."),
        ("Don't shrug your shoulders up.",),
        3, 10, 5, "2 times a day",
        Figure(sitting(hand_r_at=None, arm_r=(-90, 0)), sitting(hand_r_at=None, arm_r=(-125, -20)),
               moves=("elbow_r",), props=SIT_PROPS),
        equipment=("chair",), aliases=("scapular retraction", "scapular squeeze", "shoulder blade squeeze")),
    Exercise(
        "thoracic_extension", "Upper back extension over a chair", "Neck and upper back",
        "Eases stiffness in the middle of the back, which helps posture and lets the neck and shoulders move "
        "more freely.",
        ("Sit on a chair with a backrest that reaches the middle of your back.",
         "Put your hands behind your head and keep your elbows in.",
         "Gently lean back over the top of the backrest, looking up a little. Return to upright."),
        ("Support your head with your hands; don't pull on your neck.",),
        2, 10, 0, "Once a day",
        Figure(sitting(hand_r_at=(-0.065, 0.69), flip_arm_r=True),
               sitting(trunk=112, spine_curve=-0.05, head=118, hand_r_at=(-0.17, 0.66), flip_arm_r=True),
               moves=("head",), props=SIT_PROPS),
        equipment=("chair",), aliases=("thoracic extension", "seated thoracic extension", "upper back extension")),

    # --- Shoulder --------------------------------------------------------------
    Exercise(
        "pendulum", "Pendulum swings", "Shoulder",
        "Gently moves a stiff or painful shoulder, using the weight of the arm, without working the shoulder "
        "muscles.",
        ("Lean forward with your good hand on a table or chair.",
         "Let your sore arm hang straight down, relaxed.",
         "Rock your body gently so the arm swings forwards and back, then side to side, then in small circles."),
        ("Keep the shoulder relaxed; your body makes the movement.",),
        2, 10, 0, "3 times a day",
        Figure(Pose(hip=(-0.10, STAND_HIP[1]), trunk=45, head=40, hand_l_at=CHAIR_BACK_TOP,
                    arm_r=(-90, -90), leg_l=(-95, -95, 0), leg_r=(-82, -82, 0)),
               Pose(hip=(-0.10, STAND_HIP[1]), trunk=45, head=40, hand_l_at=CHAIR_BACK_TOP,
                    arm_r=(-62, -62), leg_l=(-95, -95, 0), leg_r=(-82, -82, 0)),
               moves=("hand_r",), props=CHAIR_PROPS),
        equipment=("chair",), aliases=("pendulum", "pendulums", "Codman's exercise", "codman pendulum")),
    Exercise(
        "arm_raise_forward", "Arm raises forward (shoulder flexion)", "Shoulder",
        "Restores and strengthens the shoulder's ability to lift the arm in front of you and overhead.",
        ("Stand tall with your arm by your side, thumb pointing forward.",
         "Raise your arm forward and up as far as is comfortable.",
         "Lower it slowly."),
        ("Don't hitch your shoulder or lean back.", "Hold a light weight only when your physiotherapist says so."),
        3, 10, 0, "Once a day",
        Figure(standing(), standing(arm_r=(82, 85)), moves=("hand_r",)),
        aliases=("shoulder flexion", "forward arm raise", "front raise", "arm raise")),
    Exercise(
        "wall_walk", "Finger walks up the wall", "Shoulder",
        "Gently increases how high you can lift your arm, using the wall for support.",
        ("Stand facing a wall, an arm's length away.",
         "Put your fingertips on the wall at shoulder height.",
         "Walk your fingers up the wall as high as is comfortable. Hold, then walk them back down."),
        ("Step closer to the wall as it gets easier.", "Don't shrug your shoulder."),
        2, 10, 5, "2 times a day",
        Figure(standing(hand_r_at=(0.24, 0.70)), standing(hand_r_at=(0.235, 0.985)), moves=("hand_r",),
               props=(("wall", 0.255),)),
        equipment=("wall",), aliases=("wall walk", "wall crawl", "finger ladder", "wall climb")),
    Exercise(
        "lateral_raise", "Arm raises to the side", "Shoulder",
        "Strengthens the shoulder muscles that lift your arm out to the side.",
        ("Stand tall with your arms by your sides, palms facing in.",
         "Lift your arms out to the side, up to shoulder height.",
         "Lower them slowly."),
        ("Keep your shoulders down, away from your ears.", "Add a light weight only when this is easy."),
        3, 10, 0, "Once a day",
        Figure(standing(view="front", arm_r=(-85, -85), arm_l=(-95, -95), leg_r=(-88, -90, -90), leg_l=(-92, -90, -90)),
               standing(view="front", arm_r=(0, 0), arm_l=(180, 180), leg_r=(-88, -90, -90), leg_l=(-92, -90, -90)),
               moves=("hand_r", "hand_l")),
        aliases=("shoulder abduction", "lateral raises", "side raise", "abduction")),
    Exercise(
        "external_rotation_band", "Turning the arm out with a band (external rotation)", "Shoulder",
        "Strengthens the rotator cuff muscles at the back of the shoulder, which keep the joint centred and "
        "steady.",
        ("Stand side-on to a door with a band tied at elbow height on the other side of your body.",
         "Keep your elbow bent at a right angle and tucked into your side.",
         "Turn your forearm outwards, away from your tummy, against the band. Return slowly."),
        ("A rolled towel between your elbow and side helps keep the elbow in.",),
        3, 10, 0, "Once a day",
        Figure(standing(view="front", arm_r=(-90, 180), arm_l=(-92, -92), leg_r=(-88, -90, -90),
                        leg_l=(-92, -90, -90)),
               standing(view="front", arm_r=(-90, 0), arm_l=(-92, -92), leg_r=(-88, -90, -90),
                        leg_l=(-92, -90, -90)),
               moves=("hand_r",), props=(("band", -0.42, 0.62, "hand_r"),)),
        equipment=("resistance band",), aliases=("external rotation", "ER with band", "shoulder external rotation")),
    Exercise(
        "internal_rotation_band", "Turning the arm in with a band (internal rotation)", "Shoulder",
        "Strengthens the rotator cuff muscles at the front of the shoulder, which keep the joint centred and "
        "steady.",
        ("Stand side-on to a door with a band tied at elbow height on the same side as your arm.",
         "Keep your elbow bent at a right angle and tucked into your side.",
         "Pull your forearm in across your tummy against the band. Return slowly."),
        ("A rolled towel between your elbow and side helps keep the elbow in.",),
        3, 10, 0, "Once a day",
        Figure(standing(view="front", arm_r=(-90, 0), arm_l=(-92, -92), leg_r=(-88, -90, -90),
                        leg_l=(-92, -90, -90)),
               standing(view="front", arm_r=(-90, 180), arm_l=(-92, -92), leg_r=(-88, -90, -90),
                        leg_l=(-92, -90, -90)),
               moves=("hand_r",), props=(("band", 0.55, 0.62, "hand_r"),)),
        equipment=("resistance band",), aliases=("internal rotation", "IR with band", "shoulder internal rotation")),
    Exercise(
        "band_row", "Rowing with a band", "Shoulder",
        "Strengthens the muscles of the upper back and the back of the shoulders, which help posture and "
        "steady the shoulder blades.",
        ("Tie a band to a door handle at chest height and stand facing it, holding the ends.",
         "Pull your elbows back, squeezing your shoulder blades together.",
         "Return slowly."),
        ("Keep your shoulders down and your back straight.",),
        3, 10, 0, "Once a day",
        Figure(standing(arm_r=(-8, -8)), standing(arm_r=(-150, 5)), moves=("hand_r",),
               props=(("band", 0.62, 0.75, "hand_r"),)),
        equipment=("resistance band",), aliases=("band row", "seated row", "rows", "resisted row")),
    Exercise(
        "cross_body_stretch", "Across-the-body shoulder stretch", "Shoulder",
        "Stretches the back of the shoulder, which can get tight and limit reaching across or behind you.",
        ("Stand or sit tall.",
         "Bring one arm across your chest and hold it above the elbow with your other hand.",
         "Gently pull it closer until you feel a stretch at the back of the shoulder. Hold."),
        ("Keep your shoulder down; don't twist your body.",),
        3, 0, 30, "2 times a day",
        Figure(standing(view="front", arm_r=(178, 178), hand_l_at=(-0.05, 0.745), flip_arm_l=False,
                        leg_r=(-88, -90, -90), leg_l=(-92, -90, -90))),
        aliases=("cross body stretch", "posterior shoulder stretch", "cross-arm stretch")),

    # --- Ankle and foot --------------------------------------------------------
    Exercise(
        "ankle_pumps", "Ankle pumps", "Ankle and foot",
        "Keeps the ankle moving and helps blood flow in the legs, especially when you are less active.",
        ("Lie or sit with your legs out straight.",
         "Pull your toes up towards you, then point them away.",
         "Keep the movement smooth and steady."),
        ("Tell your physiotherapist or doctor straight away about new calf pain, swelling or redness.",),
        2, 20, 0, "Every hour while resting",
        Figure(lying(leg_r=(0, 0, 112)), lying(leg_r=(0, 0, 35)), moves=("toe_r",)),
        aliases=("ankle pump", "foot pumps", "ankle circles")),
    Exercise(
        "calf_raise", "Heel raises (calf raises)", "Ankle and foot",
        "Strengthens the calf muscles, which push you forward when you walk and support the ankle and Achilles "
        "tendon.",
        ("Stand holding the back of a chair, feet hip-width apart.",
         "Rise up onto your toes as high as you can.",
         "Lower your heels slowly."),
        ("Keep your weight over your big toes, not rolling out.",),
        3, 12, 0, "Once a day",
        Figure(holding_chair(), holding_chair(leg_r=(-90, -90, -38), fix=("toe_r", 0.075, 0.006)),
               moves=(("ankle_r", -0.08, 0.06),), props=CHAIR_PROPS),
        equipment=("chair",), aliases=("calf raise", "heel raise", "heel raises", "calf raises", "toe raises")),
    Exercise(
        "calf_stretch", "Calf stretch against a wall", "Ankle and foot",
        "Stretches the calf muscles and Achilles tendon, which helps heel pain and ankle stiffness.",
        ("Stand facing a wall with your hands on it.",
         "Step one foot back, keeping that leg straight and the heel on the floor.",
         "Bend your front knee and lean towards the wall until you feel a stretch in the back calf. Hold."),
        ("Keep your back foot pointing forward.",),
        3, 0, 30, "2 times a day",
        Figure(Pose(hip=(0.0, 0.43), trunk=80, hand_r_at=(0.36, 0.72), foot_r_at=(0.22, GROUND), leg_r=(0, 0, 0),
                    foot_l_at=(-0.25, GROUND), leg_l=(0, 0, 0)), props=(("wall", 0.375),)),
        equipment=("wall",), aliases=("calf stretch", "gastrocnemius stretch", "wall calf stretch")),
    Exercise(
        "single_leg_balance", "Standing on one leg", "Ankle and foot",
        "Improves balance and trains the small muscles around the ankle and hip that stop you turning your "
        "ankle or falling.",
        ("Stand next to a chair or worktop, touching it lightly.",
         "Lift one foot off the floor and balance on the other leg.",
         "Hold, then swap legs. As it gets easier, let go or close your eyes."),
        ("Always have something sturdy within reach.",),
        3, 0, 30, "Once a day",
        Figure(holding_chair(leg_l=(-35, -105, -15)), props=CHAIR_PROPS), equipment=("chair",),
        aliases=("single leg stance", "one leg balance", "single leg balance", "balance")),
]

BY_ID = {e.id: e for e in EXERCISES}


@functools.lru_cache(maxsize=256)
def picture(library_id, scale=1):
    """PNG bytes of a library exercise's illustration (drawn once, then cached)."""
    return render_png(BY_ID[library_id].figure, scale)
