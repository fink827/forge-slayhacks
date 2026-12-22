"""The everyday words for what people ask a machine for, and what FORGE can do with each: plain data, read by kind.py.

Copied from the lessons FORGE's own model is taught with (ownmodel/daily.py), which the website itself does not load. tests/test_systems_kind.py
compares the two, so neither can say "FORGE can't make this" of something the other makes. Phrases are separated by " | "."""
from __future__ import annotations

# what FORGE makes: the design's key, and every way to ask for it
MADE: dict[str, str] = {
    "table": (
        "table | side table | coffee table | desk | end table | bedside table | workbench | display table | table on legs | doll table | nightstand | "
        "a flat top on four legs | a plate on legs | something with a flat top and legs | a top with legs under it | a tabletop with legs | "
        "a platform on four legs | I have nowhere to put my tools, make me a table. | I need somewhere to put my coffee, so a table."),
    "riser": (
        "monitor stand | laptop riser | laptop stand | monitor riser | screen riser | printer stand | speaker stand | TV stand | riser | keyboard riser | "
        "desk riser | aquarium stand | stand | something to raise my laptop | something to lift my monitor up a bit | something to put my screen on | "
        "a platform that raises my laptop | a low stand on legs | a thing to raise my monitor | something to get my laptop higher | a stand for my monitor | "
        "a stand for my printer | My screen is too low, I need something under it. | My laptop sits too low. Can you make something to raise it? | "
        "my monitor is too low | my neck hurts because my screen is so low"),
    "plant": (
        "plant stand | flower pot stand | round table | pot stand | stand for a plant | stand for a flower pot | planter stand | vase stand | "
        "round side table | something to put my plant on | something to hold a flower pot off the floor | something for my plants to stand on | "
        "a round top on four legs | a place for my cactus | something to set a vase on | My plant needs to be higher up, make a stand for it. | "
        "my plant sits on the floor and gets no light, I need a stand for it | I bought a plant and need something to put it on."),
    "stool": (
        "stool | milking stool | kids stool | round stool | bar stool | three-legged stool | something to sit on | a round seat on legs | a seat with legs | "
        "a seat without a back | I need something to sit on."),
    "shelf": (
        "shelf | bookshelf | shelving unit | rack | spice rack | shoe rack | storage rack | set of shelves | bookcase | display shelf | wine rack | "
        "storage shelf | shelf unit | something to store my books on | something to put my shoes on | a place for my spices | shelves on top of each other | "
        "a few shelves | a place to keep my jars | shelves for my room | something with several levels | My books are all over the floor, I need a shelf. | "
        "I have too many shoes, make me a rack. | I'm out of space for my jars, I need shelves."),
    "sandwich": (
        "plate sandwich | spacer frame | standoff frame | two plates with spacers between them | two plates held apart | a sandwich of two plates | "
        "two plates one above the other | a plate above another plate | two plates on standoffs | two flat plates with a gap between them | "
        "two plates screwed together with spacers"),
    "pedestal": (
        "cake stand | pedestal | display pedestal | cupcake stand | pedestal table | bistro table | bird bath stand | fruit stand | trophy stand | "
        "something to show a cake on | something to put a wedding cake on | a round plate on a column | a round top on a central leg | "
        "something to display a trophy on | I'm baking a cake and need something to present it on."),
    "roll": (
        "paper towel holder | kitchen roll holder | ring holder | bracelet holder | toilet paper stand | paper towel stand | ring toss post | donut stand | "
        "kitchen paper holder | something to put a paper towel roll on | a post on a round base | an upright rod on a base | "
        "something to stack toilet rolls on | something to hold my kitchen roll | a post that stands on its own | my paper towels keep rolling away"),
    "phone": (
        "phone stand | phone holder | smartphone stand | iPhone stand | business card holder | cell phone stand | phone dock | desk phone stand | "
        "calendar stand | something to lean my phone against | something that holds my phone upright | something to prop up my phone | a stand for my phone | "
        "a holder for my phone | something to stand my phone on while I cook | something to hold business cards | "
        "My phone keeps falling over, make something to hold it. | I want to watch videos while I cook, make something for my phone."),
    "book": (
        "tablet stand | book stand | cookbook stand | iPad stand | picture stand | recipe book holder | music stand for a table | plate display stand | "
        "sign holder | photo stand | menu stand | cookbook holder | something to lean a tablet against | something that holds a book upright | "
        "something to hold my cookbook | a stand for my tablet | something to prop up a picture | a stand for a picture frame | "
        "something to show a painting on | something to hold sheet music on my desk | My cookbook always falls shut, I need something to stand it on. | "
        "I read recipes on my tablet and need something to lean it on."),
    "bookend": (
        "bookend | book end | end stop for a row of books | book support | L-shaped stand | something to keep my books from falling over | "
        "something that stops books tipping over | a plate standing upright on a base | an upright plate on a base | "
        "something that holds books up at the end of a row | a stop for a row of books | My books keep falling over on the shelf."),
    "napkin": (
        "napkin holder | letter holder | mail holder | serviette holder | envelope holder | tablet slot | something to keep napkins in | "
        "something that holds my letters | two walls on a base to hold letters | something for the mail on my desk | something to stand envelopes in | "
        "My mail is lying everywhere, make something to hold it."),
    "dividers": (
        "toast rack | file sorter | dish rack | plate rack | record rack | vinyl record holder | drying rack for plates | paper sorter | magazine rack | "
        "cutting board rack | folder organizer | desk organizer for files | pan lid rack | something to dry plates in | something to sort my papers with | "
        "something to stand plates in | a base with dividers | something to keep my records upright | something to hold toast | "
        "a base with upright dividers to sort files | My papers are a mess, I need something to sort them."),
    "bench": (
        "bench | footstool | step stool | foot rest | garden bench | step | shoe bench | park bench | foot stool | footrest | something to rest my feet on | "
        "a seat on two side panels | something to step on | something to reach the top shelf with | a plank on two supports | a bench without a back | "
        "I can't reach the top cupboard, make me a step. | My feet don't reach the floor at my desk."),
    "bridge": (
        "bridge | model bridge | toy bridge | train bridge | bridge with railings | footbridge | something my toy trains can cross | a bridge for toy cars | "
        "a deck on two piers | something that goes over my toy river | My son wants a bridge for his toy trains."),
    "tubes": (
        "pen holder | test tube rack | pencil holder | marker stand | screwdriver rack | paint brush holder | toothbrush holder | test tube stand | "
        "pen stand | tool holder with holes | makeup brush holder | something to keep my pens in | something to stand test tubes in | "
        "a plate with holes to put pens in | something that holds my screwdrivers | a holder for my paint brushes | something to stick my pencils in | "
        "My pens are all over my desk. | I can never find a pen, make something to keep them in."),
    "headphones": (
        "headphone stand | headset stand | headphone holder | necklace stand | jewelry stand | headset holder | hat stand | earphone stand | "
        "something to hang my headphones on | a place for my headset | a post with a bar across the top | something to hang necklaces on | "
        "somewhere to put my headphones | My headphones always lie on the floor."),
    "box": (
        "box | box with a lid | jewelry box | storage box | lunch box | project box | electronics enclosure | enclosure | gift box | parts box | "
        "case for a circuit board | junction box | keepsake box | tool box | toolbox | screw box | something to keep my screws in | a box I can close | "
        "a box to keep small parts in | a case for my Raspberry Pi | a case for my Arduino | something to put my electronics in | a container with a lid | "
        "a box for my rings | My screws are all over the place, make me a box. | I need to protect a circuit board from dust."),
    "tray": (
        "tray | open box | crate | storage bin | desk tray | box without a lid | parts bin | planter box | cat litter box | bin | toy box without a lid | "
        "key tray | sorting tray | letter tray | seed tray | something to put my keys in when I come home | a box that is open at the top | "
        "a tray for my tools | something to throw my toys in | somewhere to put my coins | a container without a lid | "
        "I always lose my keys, make something to put them in."),
    "cup": (
        "cup | pencil cup | vase | flower pot | plant pot | pen cup | round container | tumbler | bucket | cylinder with a bottom | utensil holder | "
        "round bin | toothbrush cup | waste paper bin | planter | pot for a plant | something to drink from | something to put flowers in | "
        "something to plant my basil in | a round pot | something to carry water in | a round container for my pens | a container for my cooking spoons | "
        "Someone gave me flowers and I have nothing to put them in."),
    "turntable": (
        "turntable | motorised turntable | motorized turntable | rotating platform | rotating display stand | electric turntable | pottery wheel | "
        "spinning platform | revolving stage | photo turntable | rotating plate | rotating table | spinning display | rotary table | motorized lazy susan | "
        "cake turntable with a motor | rotating stage | turning platform | something that spins a cake | something that slowly rotates a product for photos | "
        "a plate that turns by itself | a disc that a motor turns | something that spins | a thing that rotates | a spinning disc | "
        "something that turns a model around | a platform that spins | a motor that spins a disc | something to rotate a camera target | "
        "a machine that spins things | something that makes my figurine turn | a motor turning a plate on legs | "
        "I sell shoes online and want to film them from every side. | I want to photograph things from all sides. | I want my trophy to spin slowly. | "
        "I want to decorate a cake while it turns."),
    "carousel": (
        "carousel | merry-go-round | toy carousel | merry go round | music box carousel without the music | model carousel | fairground carousel | "
        "a ride that goes round with a roof on it | something like a merry-go-round | a roundabout with poles and a roof | a spinning ride for dolls | "
        "My kids love the fair, make a little merry-go-round."),
    "susan": (
        "lazy susan | hand-turned turntable | lazy suzan | spinning tray | spinning spice tray | rotating tray | turntable without a motor | "
        "manual turntable | free-spinning turntable | rotating serving tray | cake decorating turntable | revolving tray | a turntable I can spin by hand | "
        "a round tray that turns | something so everyone can reach the salt | a tray I can spin by hand | a disc that spins freely on a bearing | "
        "a turntable that spins freely | We can never reach the sauces at dinner, make something that turns."),
    "robot": (
        "robot | robot base | robot chassis | mobile robot | rover | robot on wheels | driving robot | wheeled robot | robot platform | two-wheeled robot | "
        "two-wheel robot | robot vacuum base | robot that drives around | robot I can drive | delivery robot | robot kit | robot with two wheels | "
        "robot with two motors | battle bot base | something that drives around | a little robot that rolls around | a robot for my kid to program | "
        "something on wheels that drives by itself | a base for my robot | the bottom part of a robot | a vehicle with two driven wheels | "
        "a machine that can drive across the floor | a moving platform | a thing that drives | I want to get into robotics, what can you make? | "
        "I want to build my first robot. | My son wants a robot. | let's build a robot together"),
    "car": (
        "robot car | four-wheeled robot | four-wheel drive robot | 4WD robot | 4-wheel robot | motorised car | motorized car | electric toy car | "
        "robot buggy | RC car chassis | car with motors | robot with four wheels | robot with 4 wheels | car that drives | car that drives itself forward | "
        "four wheel drive car | all-wheel-drive robot | motorized cart | robot truck | a car with a motor on every wheel | a robot that looks like a car | "
        "a robot with four driven wheels | a chassis with four powered wheels | something like an RC car | a vehicle with four motors | "
        "a base for a remote control car | My son wants a robot car. | We're racing robots at school and I need a car."),
    "rover": (
        "six-wheeled rover | Mars rover | six-wheeled robot | 6-wheel robot | moon rover | space rover | robot with six wheels | 6x6 robot | planet rover | "
        "a robot like the ones on Mars | something like the Mars rover | a vehicle with six driven wheels | a robot to explore the moon | "
        "We're doing a project about Mars and need a rover."),
    "toy_car": (
        "toy car | push car | toy truck | model car | pull-along toy | car for my kid to push | push-along car | pinewood derby car | car without a motor | "
        "soapbox car model | car | a car my son can push around | a car that rolls down a ramp | a car with four wheels and no motor | "
        "something my kid can push around the floor | a simple car that rolls | It's my nephew's birthday and he loves cars."),
    "cart": (
        "cart | trolley | wagon | dolly | hand cart | rolling platform | flatbed cart | four-wheeled cart | pull cart | plant trolley | "
        "cart with four wheels | moving dolly | rolling base | board on wheels | something to roll heavy things around on | a platform on wheels I can push | "
        "a board with wheels under it | something to move my plants around with | a flat thing with four wheels | something with wheels to put boxes on | "
        "My plant pots are too heavy to carry. | I have to move a lot of boxes."),
    "wheelset": (
        "wheelset | wheel set | set of wheels on an axle | axle with two wheels | axle with wheels | two wheels on an axle | two wheels joined by a rod | "
        "an axle with a wheel on each end | a shaft with a wheel at both ends | wheels on a shaft | some wheels on an axle"),
    "arm": (
        "robot arm | robotic arm | mechanical arm | two-joint robot arm | robot arm with two joints | SCARA arm | drawing robot arm | jointed arm | "
        "arm with two joints | arm with an elbow | articulated arm | industrial robot arm | robot arm with two motors | moving arm | "
        "an arm that can reach for things | something that moves like an arm | an arm with a shoulder and an elbow | "
        "a robot that can reach things on my desk | an arm like the ones in car factories | something to reach across my desk | "
        "an arm that bends in the middle | I want a robot that can reach things for me. | I'd love to have one of those factory robots on my desk."),
    "arm_3": (
        "three-joint robot arm | robot arm with three joints | robot arm with 3 joints | robot arm with three motors | 3-axis robot arm | three-jointed arm | "
        "robot arm with a wrist | 3 axis arm | arm with three joints | an arm with a shoulder, an elbow and a wrist | a robot arm that bends in three places | "
        "an arm with three motors | an arm that can turn its hand"),
    "sweep": (
        "motorised arm | motorized arm | swinging arm | rotating arm | sweeping arm | arm on a motor | motor-driven arm | arm with just a motor | "
        "spinning arm | a motor that swings an arm | something that swings an arm around | an arm that goes round and round | "
        "something that sweeps across a table | a motor with an arm that turns | an arm that a motor turns | "
        "I want something that pushes marbles off a table."),
    "barrier": (
        "parking barrier | barrier gate | boom gate | car park barrier | toll gate | railway crossing barrier | boom barrier | toy parking gate | "
        "level crossing gate | a barrier that goes up and down | a gate arm that lifts | something like the barrier at a parking garage | "
        "an arm that goes up to let cars through | My kid is building a car park and wants a barrier."),
    "gearbox": (
        "gearbox | gear reduction | gear reducer | speed reducer | reduction gearbox | gearbox for a motor | gearbox for a stepper motor | torque multiplier | "
        "transmission | geared motor | motor with a gearbox | gear drive | spur gear gearbox | stepper gearbox | gear motor | "
        "something that makes a motor slower and stronger | something to slow a motor down | something that gives my motor more torque | "
        "gears that make a motor stronger | something that trades speed for torque | gears to slow down a motor | a box of gears for my motor | "
        "something that makes a motor turn slower | My motor is too weak. | My motor spins too fast, can you slow it down? | "
        "my motor is too fast and has no power | My motor isn't strong enough to lift the arm."),
    "gears": (
        "gear demo | gear toy | set of gears | gear model | gear display | gear train | set of meshing gears | two gears that turn each other | "
        "two gears that mesh | a small gear and a big gear | gears I can turn by hand | something that shows how gears work | two gears on a board | "
        "some gears that turn together | a big gear driven by a small gear | I teach physics and want to show how gears work."),
    "gripper": (
        "gripper | robot gripper | robot hand | claw | robot claw | grabber | mechanical claw | two-finger gripper | claw machine claw | "
        "gripper for a robot arm | robotic claw | motorised claw | pincer | picker | two-fingered gripper | clamp that opens and closes | robotic gripper | "
        "something that can grab things | something to pick up small objects | something that picks up an egg | a claw that opens and closes | "
        "a hand for my robot | something that grabs a can | something that can pick up a ball | a thing that holds stuff and lets go | "
        "something to pick up a cup | two fingers that close on things | something like a claw machine | a tool that grips parts | My robot needs a hand. | "
        "I want my robot to pick things up."),
    "motor_stand": (
        "motor stand with a wheel | wheel on a motor stand | motor with a wheel on a stand | powered wheel | motor test stand | driven wheel on a base | "
        "wheel driven by a motor | a motor on a stand that turns a wheel | a wheel that a motor turns | something that spins a wheel | "
        "a motor on a base with a wheel | a wheel with its own motor on a base"),
    "motor_mount": (
        "motor mount | motor holder | motor bracket | stepper motor mount | stepper holder | mount for a NEMA 17 | motor stand | stand for a motor | "
        "NEMA 17 mount | NEMA 17 holder | motor support | something to hold a motor | something to hold a NEMA 17 motor | a motor on a bracket | "
        "a bracket that holds a motor | something to bolt my stepper to | a motor screwed to a base | a holder for my stepper motor | "
        "My motor keeps rolling off the table."),
    "motor_wheel": (
        "motor with a wheel | wheel on a motor | stepper with a wheel | motor and wheel | a wheel straight on a motor shaft | "
        "just a motor with a wheel on it | a motor with a wheel on its shaft | only a motor and a wheel"),
    "motor_disc": (
        "motor with a disc | disc on a motor | spinning disk on a motor shaft | motor with a flywheel | flywheel on a motor | just a motor with a disc on it | "
        "a motor with a round plate on its shaft | only a motor and a disc"),
    "winch": (
        "winch | motorised spool | spool winder | motorized winch | motorised reel | electric winch | filament winder | thread winder | yarn winder | "
        "cable winder | bobbin winder | string winder | electric reel | wire winder | winding machine | fishing line winder | something that winds up string | "
        "something to wind thread onto a spool | a motor that turns a spool | something that reels in a line | a machine that winds yarn | "
        "something that rolls up my cable | a motor with a spool on it | I have loose filament that needs to go on a spool. | "
        "My yarn is a tangled mess, make something that winds it up."),
    "crank": (
        "hand winch | hand-cranked winch | manual winch | kite reel | cable reel | hand reel | reel with a crank | spool with a crank | hand-cranked spool | "
        "crank reel | extension cord reel | hose reel | reel | windlass | manual reel | something to roll up my cable by hand | "
        "a spool I can turn with a handle | a crank that winds up string | something to wind a rope up with by hand | a reel with a handle | "
        "a spool with a handle to turn it | something with a crank | My extension cord is always tangled, I want to crank it up."),
    "roller": (
        "roller | rolling drum | idler roller | roller on bearings | drum on a shaft | roller stand | paint roller stand | guide roller | roller support | "
        "foot roller | a drum that spins freely | a cylinder that turns on a shaft | something to roll a pipe on | a roller that turns in bearings | "
        "a roller for my feet | a roller to feed paper over"),
    "shaft": (
        "shaft in bearings | axle in bearings | shaft on bearings | rotating shaft | shaft stand | bearing stand | shaft that spins freely | "
        "free-spinning axle | shaft support | rotisserie spit stand | a rod that spins freely | a shaft turning in two bearings | "
        "something to hold a spinning shaft | an axle that turns in ball bearings | a shaft held at both ends | a rod I can spin by hand | "
        "a shaft in ball bearings on a plate"),
    "prize": (
        "prize wheel | wheel of fortune | spinning wheel | raffle wheel | spin the wheel game | lucky wheel | wheel to spin for prizes | party wheel | "
        "roulette wheel | decision wheel | a wheel you spin to win a prize | a big wheel I can spin by hand | a wheel that decides who does the dishes | "
        "an upright wheel that spins | something to spin at a party | a wheel that keeps spinning when I push it | "
        "We never agree on what to eat, make a wheel that decides. | We're having a school fair and need a game."),
    "seesaw": (
        "seesaw | see-saw | teeter-totter | toy seesaw | balance beam | rocker | teeter totter | tilting plank | a plank that tips up and down | "
        "a board that rocks on an axle | something dolls can rock on | a beam that tilts in the middle | something that shows how a lever works | "
        "I want to teach my class about levers."),
    "stirrer": (
        "stirrer | mixer | pot stirrer | paint mixer | paint stirrer | automatic stirrer | motorised stirrer | motorized stirrer | stirring machine | "
        "drink stirrer | sauce stirrer | tea stirrer | cocktail mixer | epoxy mixer | something that stirs my soup | something to mix paint | "
        "a paddle that a motor turns | something that stirs a pot for me | something that keeps my sauce moving | a machine that stirs my coffee | "
        "a motor that stirs a cup | My sauce always burns because I forget to stir it. | I'm tired of stirring risotto."),
}

# what it can't: what is missing, and the things that need it
LACKS: dict[str, str] = {
    "propellers": (
        "drone | quadcopter | helicopter | toy helicopter | toy plane with a propeller | wind turbine | flying robot | hovercraft | propeller plane | "
        "flying drone | windmill | motor boat | submarine | something that flies | a robot that can fly | a drone that delivers packages | "
        "something that hovers over my desk | a drone for filming"),
    "wings": (
        "airplane | plane | glider | paper plane launcher | jet | ornithopter | flying bird | an aeroplane that really flies | "
        "something with wings that flaps | a bird that flies"),
    "steering parts": (
        "bicycle | bike | scooter | kick scooter | tricycle | go-kart | soapbox racer I can steer | car with a steering wheel | wheelchair | skateboard | "
        "unicycle | car I can steer | something I can ride to school | a car that can turn its front wheels | a vehicle with a steering wheel | "
        "a robot with Ackermann steering"),
    "engines or pumps": (
        "motorcycle | lawn mower | chainsaw | petrol engine | steam engine | V8 engine | rocket | jet engine | water pump | fish tank pump | water gun | "
        "squirt gun | fountain | leaf blower | pressure washer | real car | tractor | jetpack | aquarium pump | bicycle pump | soda machine | "
        "washing machine | dishwasher | steam cleaner | a car with an engine | something that pumps water | something that empties my flooded basement | "
        "a rocket that goes to space | something that waters my plants | a car that runs on petrol"),
    "belts or pulleys": (
        "treadmill | conveyor belt | conveyor | belt sander | belt drive | escalator | sushi conveyor | belt-driven turntable | "
        "a belt that moves boxes along | something that carries parts along on a belt | a motor that drives a wheel with a belt | a moving belt for packages"),
    "chains or sprockets": (
        "chain drive | bike chain | chain hoist | motorcycle chain drive | roller chain conveyor | a motor that drives a wheel with a chain | "
        "two sprockets with a chain around them"),
    "springs": (
        "trampoline | mousetrap | mouse trap | pogo stick | jack-in-the-box | wind-up toy | nerf gun | catapult | crossbow | shock absorber | spring scale | "
        "ballpoint pen | pinball machine | clothespin | toy gun | stapler | wind-up car | ball launcher | something bouncy | something that shoots darts | "
        "something that launches a ball | a car you pull back and let go | a toy that jumps"),
    "hinges": (
        "door | folding table | folding chair | scissors | nutcracker | folding stand | garden gate | pliers | cabinet door | suitcase | mailbox | cabinet | "
        "wardrobe | treasure chest with a hinged lid | trap door | deck chair | foldable shelf | ironing board | a table that folds flat | "
        "something with a lid that opens | a chair I can fold up | a door that opens by itself | a box whose lid flips open"),
    "linear rails or linear bearings": (
        "3D printer | CNC machine | laser cutter | camera slider | plotter | sliding door | pen plotter | drawer slide | milling machine | XY table | "
        "sliding table | engraving machine | label printer | something that slides back and forth | a machine that draws pictures on paper | "
        "a carriage that slides along a rail | a machine that 3D prints"),
    "lead screws or ball screws": (
        "standing desk | car jack | screw jack | vise | bench vise | scissor lift | linear actuator | height-adjustable desk | lifting platform | "
        "screw press | C-clamp | a desk that goes up and down | a table I can raise with a motor | something that lifts a car | "
        "a platform that moves up and down"),
    "ropes or cables": (
        "crane | elevator | lift for my dollhouse | yo-yo | zip line | pulley system | puppet | block and tackle | tower crane | cable car | ski lift | "
        "marionette | swing | well with a bucket on a rope | a crane that lifts things with a hook | something that hoists a bucket on a rope | "
        "something that pulls a rope | a winch with a rope and a hook on it"),
    "fans": (
        "fan | desk fan | ceiling fan | cooling fan | vacuum cleaner | air purifier | ventilator | PC fan | hand fan with a motor | air conditioner | "
        "robot vacuum that sucks up dust | something that blows air | something to cool my room | something to keep me cool in summer | "
        "something that sucks up dust"),
    "heaters": (
        "toaster | kettle | hair dryer | oven | coffee machine | coffee maker | soldering iron | space heater | waffle iron | egg cooker | rice cooker | "
        "glue gun | grill | stove | popcorn machine | heated blanket | electric blanket | something that makes coffee | something that boils water | "
        "something that cooks an egg | something to warm my hands | something that makes toast"),
    "lights or displays": (
        "lamp | desk lamp | flashlight | TV | television | digital clock | traffic light | night light | LED sign | lighthouse with a light | torch | "
        "projector | disco ball with lights | computer monitor | lava lamp | chandelier | reading light | smartwatch | e-reader | "
        "something that lights up my desk | something that glows in the dark | a screen that shows the weather | a light for my bike"),
    "electronics": (
        "phone | smartphone | computer | laptop | calculator | game console | alarm clock | radio | power bank | phone charger | remote control | "
        "robot that talks | keyboard | computer mouse | circuit board | battery | Wi-Fi router | walkie-talkie | smart lock | USB hub | battery charger | "
        "solar panel | record player | electric guitar | something to charge my phone | a robot I can talk to | a robot that answers my emails | "
        "something that plays video games | a device that tells me the time | something that controls my lights"),
    "speakers": (
        "speaker | bluetooth speaker | megaphone | doorbell | music player | jukebox | guitar amplifier | siren | alarm that beeps | "
        "something that plays music | something that makes noise | a speaker for my phone | something that sings"),
    "sensors": (
        "metal detector | smoke detector | thermometer | kitchen scale | bathroom scale | thermostat | self-driving car | line-following robot | "
        "obstacle-avoiding robot | security camera | motion detector | weather station | webcam | camera | speedometer | burglar alarm | "
        "a robot that follows a line | a robot that avoids walls | a car that drives itself through the city | something that measures temperature | "
        "something that weighs my luggage | a robot that follows me | something that knows when I'm home"),
    "cloth or leather": (
        "pillow | tent | umbrella | sofa | couch | mattress | hammock | backpack | parachute | curtain | bean bag | T-shirt | shoes | kite | flag | blanket | "
        "sail | teddy bear | plush toy | bouncy castle | hat | sleeping bag | lampshade | something soft to sleep on | something to keep me dry in the rain | "
        "something cuddly | something warm to wear"),
    "joints for legs": (
        "walking robot | robot dog | robot spider | humanoid robot | hexapod robot | robot that walks | robot horse | walking toy | robot crab | android | "
        "robot cat | exoskeleton | dancing robot | robot that climbs stairs | mechanical dinosaur that walks | a robot that walks like a person | "
        "a robot with legs that walk | something that climbs stairs | a robot that can dance | a dog that walks by itself"),
    "casters that swivel": (
        "three-wheeled robot | 3-wheel robot | robot with three wheels | robot with 3 wheels | office chair | shopping cart | swivel chair | "
        "rolling office chair | caster wheel | shopping trolley | hospital bed | tea trolley on casters | a robot on three wheels | "
        "a chair that rolls around my office | a car with three wheels that drives | a wheel that can turn in every direction"),
    "tracks": (
        "tank | toy tank | bulldozer | snow crawler | tracked robot | robot tank | excavator | snowmobile | caterpillar vehicle | a robot with tank tracks | "
        "something that drives on tracks like a tank"),
    "magnets": (
        "fridge magnet | compass | maglev train | magnetic levitator | magnet holder for knives | electric generator | magnetic phone mount | dynamo | "
        "something that sticks to my fridge | something that floats in the air | something that makes electricity | a train that floats"),
    "glass or lenses": (
        "telescope | microscope | mirror | glasses | magnifying glass | window | glass table | fish tank | aquarium | greenhouse | periscope | kaleidoscope | "
        "hourglass | snow globe | binoculars | light bulb | wine glass | something to see the stars with | something to look at bacteria with | "
        "something to see my face in"),
    "blades": (
        "blender | knife | circular saw | saw | pencil sharpener | meat grinder | food processor | paper shredder | razor | hedge trimmer | wood chipper | "
        "axe | lathe | sword | coffee grinder | cheese grater | juicer | electric shaver | can opener | something that chops vegetables | "
        "something that cuts paper | something that slices bread | something that shreds documents | something to cut my grass"),
    "nozzles or pipes": (
        "faucet | shower | sprinkler | sink | garden hose | water slide | toilet | drinking fountain | plumbing for my sink | spray bottle | bathtub | "
        "water tap | watering can | flute | trumpet | bubble machine | something that sprays water | something that makes bubbles | "
        "something to wash my hands in"),
    "drawer slides": (
        "drawer | chest of drawers | filing cabinet | dresser | kitchen drawer | tool chest with drawers | cash register | something with drawers | "
        "a box that slides out of a cabinet | a nightstand with a drawer"),
    "cooling parts": (
        "fridge | freezer | mini fridge | ice cream maker | ice maker | wine cooler | refrigerator | cool box that plugs in | slushie machine | "
        "something to keep my drinks cold | something that makes ice | a machine that makes ice cream"),
    "switches or clockwork": (
        "clock | wall clock | cuckoo clock | wristwatch | watch | metronome | stopwatch | kitchen timer | grandfather clock | combination lock | padlock | "
        "music box | light switch | door lock | egg timer | typewriter | something that tells the time | something that locks my door | "
        "something that rings at noon"),
    "figures or free shapes": (
        "statue of a dog | chess piece | dinosaur | rubber duck | bust of Einstein | action figure | garden gnome | doll | toy soldier | cookie cutter | "
        "face mask | Statue of Liberty | Eiffel Tower | cat figurine | dragon | mask | unicorn | skull | keychain with my name | name tag | ring | necklace | "
        "a sculpture of my cat | a model of my head | a figure of a superhero | something shaped like a heart"),
    "too large": (
        "house | skyscraper | real bridge over a river | roller coaster | cathedral | football stadium | cruise ship | space station | swimming pool | "
        "ferris wheel people can ride | garage | real crane for a building site | bus | train people can ride | castle | tree house | airport | barn | "
        "death star | bridge for real cars | bunk bed | king-size bed | shed | staircase for my house | carport | playground | yacht | "
        "a building with many floors | a bridge that trucks can drive over | a house for my family | something as big as a football field | "
        "a table for twenty people | a ship"),
    "not a machine": (
        "pizza | poem | sandwich | birthday cake | song | website | cat | puppy | girlfriend | essay about Rome | cup of coffee | logo for my company | joke | "
        "story about a dragon | recipe for pancakes | business plan | burger | lasagna | holiday in Spain | tattoo design | mobile app | spreadsheet | "
        "chocolate bar | picture of a sunset | bar of soap | movie | million dollars | password | cover letter | time machine | perpetual motion machine | "
        "teleporter | lightsaber | invisibility cloak | unicorn that grants wishes | Python script | thank-you note | world peace | "
        "something to make me happy | the meaning of life | my homework | dinner for my family | a way to travel back in time | something that does my taxes | "
        "a machine that never stops without any power | more time in the day | a machine that reads my mind"),
}

# words that ask for nothing
TALK = (
    "hello there | what can you do? | who are you? | how are you today? | tell me a joke | surprise me | testing testing | is anyone there? | "
    "what is this? | how does this work? | hi, how are you | make something | build anything | I don't know what to make | asdfasdf asdf | good morning | "
    "what's the weather like? | are you an AI? | what is FORGE? | can you help me? | just looking around | make me something cool | do something | "
    "blah blah blah | who won the world cup? | thanks, bye! | what should I build? | lorem ipsum dolor sit amet | qwertyuiop | is this free? | "
    "how much does this cost? | I'm bored | what do you recommend? | show me something | anything you like | what's your name?")

# something more that can't be made, said of a thing that can: what is missing, and how it is said
EXTRAS: dict[str, str] = {
    "hinges": (
        "that folds flat | that folds up | with folding legs | that I can fold away | with a hinge to change the angle | with a hinged lid | "
        "with a flip-top lid | with a hinge"),
    "drawer slides": (
        "with a drawer | with drawers | with two drawers"),
    "lights or displays": (
        "with LED lights | with a built-in lamp | with lighting | that lights up | with a screen | with headlights | with LED eyes | "
        "with a screen for a face | with lights"),
    "lead screws or ball screws": (
        "that goes up and down with a motor | with motorised height adjustment"),
    "glass or lenses": (
        "with a glass top | made of glass | with a mirror"),
    "cloth or leather": (
        "with a cushion | with a leather cover | lined with velvet | with a fabric lining"),
    "casters that swivel": (
        "on swivel casters | on casters | with swivel casters"),
    "electronics": (
        "with a wireless charger | with USB ports | with a built-in charger | with the electronics in it | with a battery | that runs on batteries | "
        "with wifi | that I control with my phone | with bluetooth | with the battery and the electronics | that I can talk to | "
        "with a Raspberry Pi built in"),
    "magnets": (
        "with magnets | that holds on by magnets | that closes with a magnet"),
    "springs": (
        "with a spring clip | with springs | with a return spring | with suspension | with spring suspension | with a spring that winds it back | "
        "that springs back"),
    "speakers": (
        "with a speaker | that plays music | that talks"),
    "switches or clockwork": (
        "with a combination lock | with a lock"),
    "heaters": (
        "that keeps things warm | with a heater | that also heats"),
    "belts or pulleys": (
        "driven by a belt | with a timing belt | driven by belts | with a belt | with pulleys and a belt"),
    "sensors": (
        "with a camera | with sensors | that stops when something is in the way | with a lidar | that avoids obstacles | that follows a line | "
        "that follows me around | that counts the turns | with a sensor"),
    "servo motors": (
        "with servos | with hobby servos | that uses a servo"),
    "pneumatic parts": (
        "driven by compressed air | with an air cylinder"),
    "worm gears": (
        "with a worm gear | with a worm drive"),
    "tracks": (
        "on tracks | with tank tracks | with caterpillar tracks"),
    "joints for legs": (
        "with legs | that can walk"),
    "steering parts": (
        "with steering | with steerable front wheels | with a steering wheel | that can steer"),
    "propellers": (
        "that can also fly"),
    "chains or sprockets": (
        "with a chain drive | with a chain"),
    "DC motors": (
        "with DC motors | with brushed DC motors | with a DC motor"),
    "engines or pumps": (
        "with an engine | with a petrol engine"),
    "tyres with air": (
        "with inflated tyres | with air-filled tires"),
    "clutches or brakes": (
        "with brakes | with a brake | with a clutch"),
    "bevel gears": (
        "with bevel gears | that turns a corner"),
    "planetary gears": (
        "with planetary gears | with a planetary stage"),
    "seals": (
        "filled with oil | that is waterproof with seals"),
    "ratchets": (
        "with a ratchet | that can only turn forwards"),
    "ropes or cables": (
        "with the rope on it | with a rope and a hook"),
}
