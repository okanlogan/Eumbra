# VMD headless SASA calculation script
# Usage: vmd -dispdev text -e sasa.tcl -args <pdb_path>

if {[llength $argv] < 1} {
    puts "ERR_ARGS"
    exit 1
}
set pdb_path [lindex $argv 0]
mol new $pdb_path type pdb waitfor all
set prot [atomselect top "protein"]
if {[$prot num] == 0} {
    puts "CHERRY_COMPLEX_SASA:0.0"
    exit 0
}
set complex_sasa [measure sasa 1.4 $prot -restrict $prot]
puts [format "CHERRY_COMPLEX_SASA:%.4f" $complex_sasa]
set chains [lsort -unique [$prot get chain]]
foreach ch $chains {
    set ch_sel [atomselect top "protein and chain '$ch'"]
    set ch_sasa [measure sasa 1.4 $ch_sel -restrict $ch_sel]
    puts [format "CHERRY_CHAIN_SASA:%s:%.4f" $ch $ch_sasa]
    $ch_sel delete
}
$prot delete
quit
